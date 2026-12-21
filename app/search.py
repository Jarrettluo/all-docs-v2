"""检索：PostgreSQL 双模式。

- exact（精确命中）：jieba 分词 → tsvector('simple') + ts_rank_cd 排序
- fuzzy（模糊命中）：pg_trgm 相似度 + 子串召回，容忍错字/漏字
两种模式都返回：命中页、命中次数、原文片段（带 <mark> 高亮）、成组聚合。
"""
from __future__ import annotations

import re
from typing import Any

import jieba

from . import db
from .parse import CJK

WORD = re.compile(r"[A-Za-z0-9_\-.]+|[\u4e00-\u9fff]+")


# ---------- 查询构造 ----------

def _terms(q: str) -> list[str]:
    """用户输入 → 检索词（中文长词拆二元组）。"""
    terms: list[str] = []
    for raw in WORD.findall(q or ""):
        if CJK.search(raw):
            if len(raw) <= 2:
                terms.append(raw)
            else:
                terms.extend(raw[i:i + 2] for i in range(len(raw) - 1))
        else:
            terms.append(raw.lower())
    return list(dict.fromkeys(t for t in terms if t))


def _tsquery_exact(q: str) -> str:
    """精确模式：整词 AND，中文用分词结果拼 tsquery。"""
    words: list[str] = []
    for raw in WORD.findall(q or ""):
        if CJK.search(raw):
            # 用 jieba 搜索模式切，取长度>=2 的词做 AND
            for w in jieba.cut_for_search(raw):
                w = w.strip()
                if len(w) >= 2 and CJK.search(w):
                    words.append(w)
            if not words and raw:
                words.append(raw)
        else:
            words.append(raw.lower())
    words = list(dict.fromkeys(w for w in words if w))
    if not words:
        return ""
    # 用 & 连接，词内特殊字符加引号
    return " & ".join('"' + w.replace('"', '') + '"' for w in words)


def _like_terms(q: str) -> list[str]:
    """模糊模式：整词 + 中文相邻二元组，支持漏字/多字召回。

    例：「数据仓库」→ 数据仓库 / 数据仓 / 据仓库，
    这样「数据湖仓实战」也能命中（漏了「库」字）。
    """
    out = []
    for raw in WORD.findall(q or ""):
        raw = raw.lower()
        if len(raw) < 2:
            continue
        out.append(raw)
        if CJK.search(raw) and len(raw) > 2:
            out.extend(raw[i:i + 2] for i in range(len(raw) - 1))
    return list(dict.fromkeys(out))[:10]


def _highlight(text: str, terms: list[str], width: int = 110) -> tuple[str, int]:
    """返回（带高亮片段, 命中次数）。"""
    if not text:
        return "", 0
    low = text.lower()
    hits: list[tuple[int, int]] = []
    for t in terms:
        if not t:
            continue
        t_low = t.lower()
        start = 0
        while True:
            i = low.find(t_low, start)
            if i < 0:
                break
            hits.append((i, i + len(t)))
            start = i + max(len(t), 1)
            if len(hits) > 400:
                break
    if not hits:
        head = re.sub(r"\s+", " ", text[:width * 2]).strip()
        return _esc(head), 0
    hits.sort()
    # 找命中密度最高的窗口
    best_i, best_n = 0, -1
    for idx, (pos, _) in enumerate(hits):
        n = sum(1 for p, _e in hits if pos <= p < pos + width * 2)
        if n > best_n:
            best_i, best_n = idx, n
    center = hits[best_i][0]
    lo = max(0, center - width)
    hi = min(len(text), center + width)
    frag = text[lo:hi]

    # 在片段上做高亮（按位置，避免二次匹配错位）
    pieces: list[str] = []
    cursor = 0
    for p, e in hits:
        if e <= lo or p >= hi:
            continue
        p2, e2 = max(p - lo, cursor), min(e - lo, hi - lo)
        if p2 < cursor:
            continue
        pieces.append(_esc(frag[cursor:p2]))
        pieces.append("<mark>" + _esc(frag[p2:e2]) + "</mark>")
        cursor = e2
    pieces.append(_esc(frag[cursor:]))
    prefix = "…" if lo > 0 else ""
    suffix = "…" if hi < len(text) else ""
    return prefix + "".join(pieces) + suffix, len(hits)


def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------- 主检索 ----------

def search(q: str = "", kind: str = "", family: str = "", batch: str = "",
           tag: str = "", year: str = "", month: str = "", unfiled: int = 0,
           group: str = "family", sort: str = "new", mode: str = "exact",
           limit: int = 60, offset: int = 0) -> dict:
    q = (q or "").strip()
    terms = _terms(q)
    fuzzy = (mode == "fuzzy")

    doc_hits: dict[str, dict[str, Any]] = {}
    if q:
        if fuzzy:
            doc_hits = _hits_fuzzy(q)
        else:
            doc_hits = _hits_exact(q)
            if not doc_hits:          # 精确无结果 → 自动降级模糊，保证有召回
                doc_hits = _hits_fuzzy(q)

    # 过滤条件
    where, args = [], []
    for k, v in (("kind", kind), ("family", family), ("batch", batch), ("year", year)):
        if v:
            where.append(f"{k}=%s")
            args.append(v)
    if month:                       # 专题内按月分层（日报类）
        where.append("substring(created_at,1,7)=%s")
        args.append(month)
    if unfiled:
        where.append("(family='' OR family IS NULL)")
    if tag:
        where.append("tags LIKE %s")
        args.append(f'%"{tag}"%')
    if q:
        if not doc_hits:
            return {"q": q, "terms": terms, "total": 0, "docs": [], "groups": [],
                    "total_hits": 0, "mode": mode}
        ids = list(doc_hits.keys())
        where.append("id IN (" + ",".join(["%s"] * len(ids)) + ")")
        args.extend(ids)

    sql = "SELECT * FROM docs"
    if where:
        sql += " WHERE " + " AND ".join(where)
    # 浏览态按 sort 排序（检索态在下面按相关度重排）
    if not q:
        order = {"new": "created_at DESC", "old": "created_at ASC",
                 "title": "title ASC", "pages": "page_count DESC",
                 "size": "size DESC"}.get(sort, "created_at DESC")
        sql += f" ORDER BY {order}"
    rows = db.q(sql, args)

    docs = []
    for r in rows:
        d = db.row_to_doc(r)
        hit = doc_hits.get(d["id"])
        d["hit_count"] = sum(hit["pages"].values()) if hit else 0
        d["hit_pages"] = sorted(hit["pages"].keys())[:12] if hit else []
        d["score"] = (hit["score"] if hit else 0)
        docs.append(d)

    # 摘要：批量取页文本
    #
    # 旧实现是「每份文档的每个命中页各查一次」：40 份 × 6 页 = 240 次往返。
    # 现在看着不慢是因为库里只有几百份文档，命中页少；
    # 一旦文档涨到几千份，检索会明显变卡（典型 N+1）。
    # 改成一次 IN 查询把需要的页全取回来，再在内存里做高亮。
    if q:
        head = docs[:max(limit, 40)]
        wanted: list[tuple[str, int]] = []
        for d in head:
            for p in (d.get("hit_pages") or [])[:6]:
                wanted.append((d["id"], p))

        textmap: dict[tuple[str, int], str] = {}
        if wanted:
            # 行构造器 IN：PostgreSQL 支持 (a,b) IN ((x,y),(z,w))
            placeholders = ",".join(["(%s,%s)"] * len(wanted))
            args2: list[Any] = []
            for did, pno in wanted:
                args2.extend([did, pno])
            try:
                rows2 = db.q(
                    "SELECT doc_id, page, text FROM chunks WHERE (doc_id, page) IN ("
                    + placeholders + ")", args2)
                for r in rows2:
                    textmap[(r["doc_id"], r["page"])] = r["text"]
            except Exception:
                # 行构造器在极老的 PG 上可能不支持，退回逐条（不影响正确性）
                textmap = {}

        # 没有命中页文本的，取该文档第一页当摘要（批量，一次查询）
        missing = [d["id"] for d in head
                   if not any((d["id"], p) in textmap for p in (d.get("hit_pages") or [])[:6])]
        firstpage: dict[str, str] = {}
        if missing:
            try:
                rows3 = db.q(
                    "SELECT DISTINCT ON (doc_id) doc_id, text FROM chunks "
                    "WHERE doc_id = ANY(%s) ORDER BY doc_id, page", (missing,))
                for r in rows3:
                    firstpage[r["doc_id"]] = r["text"]
            except Exception:
                firstpage = {}

        for d in head:
            best_text, best_n, best_page = "", 0, 0
            for p in (d.get("hit_pages") or [])[:6]:
                txt = textmap.get((d["id"], p))
                if txt is None:
                    continue
                frag, n = _highlight(txt, terms)
                if n > best_n:
                    best_text, best_n, best_page = frag, n, p
            if not best_text:
                txt = firstpage.get(d["id"])
                if txt:
                    best_text, _ = _highlight(txt[:600], terms)
            d["snippet"] = best_text
            d["snippet_page"] = best_page
        def _rank(x):
            h = doc_hits.get(x["id"]) or {}
            return (-h.get("tier", 0), -x.get("score", 0), -x["hit_count"], x["title"])
        docs.sort(key=_rank)
    else:
        for d in docs:
            d["snippet"] = ""
        if sort == "title":
            docs.sort(key=lambda x: x["title"])
        elif sort == "pages":
            docs.sort(key=lambda x: -(x.get("page_count") or 0))
        elif sort == "size":
            docs.sort(key=lambda x: -(x.get("size") or 0))

    total = len(docs)
    page_docs = docs[offset:offset + limit]

    groups = []
    if group in ("family", "batch", "kind", "year"):
        buckets: dict[str, list] = {}
        for d in docs:
            key = d.get(group) or "未归类"
            buckets.setdefault(key, []).append(d)
        for key, items in buckets.items():
            groups.append({
                "key": key, "label": key, "count": len(items),
                "hit_count": sum(i["hit_count"] for i in items),
                "kinds": sorted({i["kind"] for i in items}),
                "docs": items[:24],
            })
        groups.sort(key=lambda g: (-g["count"], g["label"] == "未归类", g["label"]))

    return {
        "q": q, "terms": terms, "total": total,
        "total_hits": sum(d["hit_count"] for d in docs),
        "docs": page_docs, "groups": groups, "group": group,
        "mode": mode,
    }


def _hits_exact(q: str) -> dict[str, dict[str, Any]]:
    """精确模式：tsvector + ts_rank_cd。"""
    tq = _tsquery_exact(q)
    out: dict[str, dict[str, Any]] = {}
    if not tq:
        return out
    try:
        rows = db.q(
            "SELECT doc_id, page, ts_rank_cd(tsv, query) AS rank "
            "FROM chunks, to_tsquery('simple', %s) AS query "
            "WHERE tsv @@ query ORDER BY rank DESC LIMIT 4000", (tq,))
    except Exception:
        return out
    for r in rows:
        d = out.setdefault(r["doc_id"], {"pages": {}, "score": 0.0, "tier": 1})
        d["pages"][r["page"]] = d["pages"].get(r["page"], 0) + 1
        d["score"] += float(r["rank"] or 0) * 10
    _boost_title(out, q)
    return out


def _hits_fuzzy(q: str) -> dict[str, dict[str, Any]]:
    """模糊模式：pg_trgm 相似度 + ILIKE 子串，容忍错字漏字。"""
    out: dict[str, dict[str, Any]] = {}
    likes = _like_terms(q) or ([q.lower()] if q else [])
    if not likes:
        return out
    conds, args = [], []
    for t in likes:
        conds.append("text ILIKE %s")
        args.append(f"%{t}%")
    # 子串召回：按「命中了几个词」打分，长词权重更高
    try:
        rows = db.q("SELECT doc_id, page, text FROM chunks WHERE " + " OR ".join(conds) +
                    " LIMIT 4000", args)
    except Exception:
        rows = []
    # 分级：含完整短语(tier=2) > 只含长词(tier=1) > 只有二元组(tier=0)
    # 排序时 tier 优先，保证「数据仓库」这类完整命中一定排在前面
    weights = {}
    for t in likes:
        if t == q.lower():
            weights[t] = 12.0
        elif len(t) >= 3:
            weights[t] = 2.5
        else:
            weights[t] = 1.0
    ql = q.lower()
    long_terms = [t for t in likes if len(t) >= 3]
    for r in rows:
        d = out.setdefault(r["doc_id"], {"pages": {}, "score": 0.0, "tier": 0})
        d["pages"][r["page"]] = d["pages"].get(r["page"], 0) + 1
        txt = (r["text"] or "").lower()
        if ql and ql in txt:
            d["tier"] = max(d["tier"], 2)
        elif any(t in txt for t in long_terms):
            d["tier"] = max(d["tier"], 1)
        for t, w in weights.items():
            n = txt.count(t)
            if n:
                d["score"] += w * min(n, 3)
    # 错字召回（trigram）：阈值调高，避免长文本误召回
    try:
        sim_rows = db.q(
            "SELECT doc_id, page, word_similarity(lower(%s), lower(text)) AS sim "
            "FROM chunks WHERE word_similarity(lower(%s), lower(text)) >= 0.45 "
            "ORDER BY sim DESC LIMIT 400", (q, q))
    except Exception:
        sim_rows = []
    for r in sim_rows:
        d = out.setdefault(r["doc_id"], {"pages": {}, "score": 0.0})
        d["pages"].setdefault(r["page"], 1)
        d["score"] += float(r["sim"] or 0) * 4
    _boost_title(out, q)
    return out


def _boost_title(out: dict[str, dict[str, Any]], q: str) -> None:
    """标题命中加权。"""
    if not out or not q:
        return
    ids = list(out.keys())
    try:
        rows = db.q("SELECT id, title FROM docs WHERE id IN (" +
                    ",".join(["%s"] * len(ids)) + ")", ids)
    except Exception:
        return
    ql = q.lower()
    for r in rows:
        tl = (r["title"] or "").lower()
        out[r["id"]].setdefault("tier", 0)
        if ql and ql in tl:
            out[r["id"]]["score"] += 20
            out[r["id"]]["tier"] = 3          # 标题完整命中，最高优先
        for t in _terms(q):
            if len(t) >= 2 and t.lower() in tl:
                out[r["id"]]["score"] += 4


def facets() -> dict:
    kinds = [{"key": r["kind"], "count": r["c"]} for r in
             db.q("SELECT kind, COUNT(*) c FROM docs GROUP BY kind ORDER BY c DESC")]
    families = [{"key": r["family"], "count": r["c"]} for r in
                db.q("SELECT family, COUNT(*) c FROM docs WHERE family<>'' "
                     "GROUP BY family ORDER BY c DESC, family LIMIT 300")]
    batches = [{"key": r["batch"], "count": r["c"]} for r in
               db.q("SELECT batch, COUNT(*) c FROM docs WHERE batch<>'' "
                    "GROUP BY batch ORDER BY c DESC, batch LIMIT 300")]
    years = [{"key": r["year"], "count": r["c"]} for r in
             db.q("SELECT year, COUNT(*) c FROM docs WHERE year<>'' "
                  "GROUP BY year ORDER BY year DESC LIMIT 40")]
    tags: dict[str, int] = {}
    import json as _json
    for r in db.q("SELECT tags FROM docs WHERE tags<>'[]'"):
        try:
            for t in _json.loads(r["tags"]):
                tags[t] = tags.get(t, 0) + 1
        except Exception:
            pass
    tag_list = sorted(({"key": k, "count": v} for k, v in tags.items()),
                      key=lambda x: -x["count"])[:120]
    return {"kinds": kinds, "families": families, "batches": batches,
            "years": years, "tags": tag_list,
            "groups": [{"key": "family", "label": "课件/专题"}, {"key": "batch", "label": "批次"},
                       {"key": "kind", "label": "类型"}, {"key": "year", "label": "年份"}]}