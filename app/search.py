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


def _parse_query(q: str) -> tuple[list[str], list[str], str]:
    """拆出「短语」「排除词」「普通词」。

    支持的语法（跟主流搜索一致，不用教就会）：
      "数据 仓库"   引号 = 短语，必须连在一起出现
      -废弃          减号 = 排除，含这个词的文档不要
      其余           普通词，全部都要有（AND）

    为什么要这个：现在只能输一堆词做 AND，用户想找「数据仓库」
    这个完整概念时，会被「数据」「仓库」分开命中的无关文档淹没；
    想排掉某个专题又没办法，只能翻页找。

    返回 (短语列表, 排除词列表, 剩下的普通查询串)。
    """
    q = q or ""
    phrases = [p.strip() for p in re.findall(r'"([^"]*)"', q) if p.strip()]
    rest = re.sub(r'"[^"]*"', " ", q)
    # 减号只认「前面是开头或空白」的，避免把 GB-2024 这种当成排除
    excludes = [e.strip() for e in re.findall(r"(?:^|\s)-([^\s-]\S*)", rest) if e.strip()]
    rest = re.sub(r"(?:^|\s)-[^\s-]\S*", " ", rest)
    return phrases, excludes, " ".join(rest.split())


def _filter_by_phrases(doc_ids: list[str], phrases: list[str],
                       excludes: list[str]) -> list[str]:
    """按短语与排除词筛 doc_id。

    短语用 ILIKE 子串匹配而不是 tsquery 短语查询：
    中文经 jieba 分词后词边界不可靠，`phraseto_tsquery` 对中文
    基本不工作；而用户写引号时期望的就是「这几个字连在一起」，
    子串匹配语义完全对得上。
    """
    if not doc_ids:
        return []
    kept = list(doc_ids)
    ph = ",".join(["%s"] * len(kept))

    for phrase in phrases:
        rows = db.q(f"SELECT DISTINCT doc_id FROM chunks WHERE doc_id IN ({ph}) "
                    "AND text ILIKE %s", kept + [f"%{phrase}%"])
        kept = [r["doc_id"] for r in rows]
        if not kept:
            return []

    if excludes:
        conds = " OR ".join(["text ILIKE %s"] * len(excludes))
        rows = db.q(f"SELECT DISTINCT doc_id FROM chunks WHERE doc_id IN ({ph}) "
                    f"AND ({conds})", kept + [f"%{e}%" for e in excludes])
        drop = {r["doc_id"] for r in rows}
        kept = [d for d in kept if d not in drop]

    return kept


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
           limit: int = 60, offset: int = 0, admin: bool = False) -> dict:
    q = (q or "").strip()
    phrases, excludes, plain = _parse_query(q)
    # 引号短语与 -排除 见 _parse_query 的说明。
    # 高亮词只取「要找的」（普通词 + 短语），不含排除词 ——
    # 把用户不想看到的东西标黄是反直觉的。
    terms = _terms(plain) + [p for ph in phrases for p in _terms(ph)]
    terms = list(dict.fromkeys(terms))
    fuzzy = (mode == "fuzzy")

    doc_hits: dict[str, dict[str, Any]] = {}
    if plain:
        if fuzzy:
            doc_hits = _hits_fuzzy(plain)
        else:
            doc_hits = _hits_exact(plain)
            if not doc_hits:          # 精确无结果 → 自动降级模糊，保证有召回
                doc_hits = _hits_fuzzy(plain)
    elif phrases or excludes:
        # 只写了短语/排除词（如 `"数据仓库"` 或 `-废弃`）：
        # 先取全部存活文档做候选，再交给短语过滤。
        # 这种情况不能用普通检索 —— plain 是空的，搜出来会是全库。
        try:
            base_ids = [r["id"] for r in db.q(
                f"SELECT id FROM docs WHERE {db.ALIVE}")]
        except Exception:
            base_ids = []
        doc_hits = {i: {"pages": {}, "score": 0.0, "tier": 0} for i in base_ids}

    if doc_hits and (phrases or excludes):
        # 短语/排除只能在 chunk 文本上判，先筛 id 再继续
        keep = set(_filter_by_phrases(list(doc_hits.keys()), phrases, excludes))
        doc_hits = {k: v for k, v in doc_hits.items() if k in keep}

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
    # 回收站里的文档不该被检索到（原文、段落全还在库里）
    where.append("COALESCE(deleted_at,'')=''")
    if not admin:
        # 专题设成「仅管理员」时，里面的文档也必须一起藏起来。
        # 只藏专题名不藏文档是自相矛盾的 —— 用户搜得到、点得开，
        # 等于这个可见性开关没作用。
        where.append(
            "NOT EXISTS (SELECT 1 FROM families f WHERE f.id = docs.family_id "
            "AND COALESCE(f.visibility,'internal')='admin_only')")
    if q:
        if not doc_hits:
            return {"q": q, "terms": terms, "total": 0, "docs": [], "groups": [],
                    "total_hits": 0, "mode": mode}
        ids = list(doc_hits.keys())
        where.append("id IN (" + ",".join(["%s"] * len(ids)) + ")")
        args.extend(ids)

    # ---- 取数与分页 ----
    #
    # 旧实现：无论浏览还是检索，一律 `SELECT * FROM docs` 把全部匹配行
    # 拉进内存，再 `docs[offset:offset+limit]` 切片。400 份文档时无感，
    # 涨到几万份时单次浏览要拉几十 MB、几百毫秒 —— 分页本该由数据库做。
    #
    # 现在分三种情况：
    #   1) 检索态：doc_hits 已把 id 限定在上千条命中内，仍需全量算相关度
    #   2) 浏览 + 要分组：分组计数改用 SQL GROUP BY（精确且便宜），
    #      文档样本只取前 MAX_SCAN 份，避免把整表读进内存
    #   3) 浏览 + 不分组：直接 LIMIT/OFFSET 下推
    base_sql = "SELECT * FROM docs"
    if where:
        base_sql += " WHERE " + " AND ".join(where)

    MAX_SCAN = 2000
    GROUPABLE = group in ("family", "batch", "kind", "year")

    # 总数用 COUNT(*) 子查询：比取回所有行快一到两个数量级
    try:
        total = int((db.q1(f"SELECT COUNT(*) AS c FROM ({base_sql}) t", args) or {}).get("c") or 0)
    except Exception:
        total = 0

    order = {"new": "created_at DESC", "old": "created_at ASC",
             "title": "title ASC", "pages": "page_count DESC",
             "size": "size DESC"}.get(sort, "created_at DESC")

    if q:
        # 检索态要全量重排（相关度在 Python 侧算）
        rows = db.q(base_sql, args)
    elif GROUPABLE:
        # 分组要看全量分布，但设上限防止内存爆掉
        rows = db.q(f"{base_sql} ORDER BY {order} LIMIT %s", args + [MAX_SCAN])
    else:
        # 纯浏览：分页交给数据库
        rows = db.q(f"{base_sql} ORDER BY {order} LIMIT %s OFFSET %s",
                    args + [limit, offset])

    docs = []
    for r in rows:
        d = db.row_to_doc(r)
        hit = doc_hits.get(d["id"])
        d["hit_count"] = sum(hit["pages"].values()) if hit else 0
        d["hit_pages"] = sorted(hit["pages"].keys())[:12] if hit else []
        d["score"] = (hit["score"] if hit else 0)
        docs.append(d)

    if q:
        def _rank(x):
            h = doc_hits.get(x["id"]) or {}
            return (-h.get("tier", 0), -x.get("score", 0), -x["hit_count"], x["title"])
        docs.sort(key=_rank)
        page_docs = docs[offset:offset + limit]
    elif GROUPABLE:
        page_docs = docs[offset:offset + limit]
    else:
        page_docs = docs

    # 摘要只给「当前这一页」做 —— 排序之后再算，保证翻到第 N 页也有摘要
    # （旧实现是在排序前对前 40 份算摘要，翻页后就没了）
    if q and page_docs:
        wanted: list[tuple[str, int]] = []
        for d in page_docs:
            d["snippet"] = ""
            d["snippet_page"] = 0
            for p in (d.get("hit_pages") or [])[:6]:
                wanted.append((d["id"], p))

        textmap: dict[tuple[str, int], str] = {}
        if wanted:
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
                textmap = {}

        missing = [d["id"] for d in page_docs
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

        for d in page_docs:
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
    else:
        for d in page_docs:
            d["snippet"] = ""

    groups = []
    if GROUPABLE:
        # 计数走 SQL（精确），文档样本用上面取到的 docs
        counts: dict[str, int] = {}
        try:
            for r in db.q(f"SELECT COALESCE(NULLIF({group},''),'未归类') AS k, "
                          f"COUNT(*) AS c FROM ({base_sql}) t GROUP BY 1", args):
                counts[r["k"]] = int(r["c"] or 0)
        except Exception:
            counts = {}

        buckets: dict[str, list] = {}
        for d in docs:
            key = d.get(group) or "未归类"
            buckets.setdefault(key, []).append(d)
        # 有计数但样本里没有的分组（超过 MAX_SCAN 时）也要出现
        for key in counts:
            if key not in buckets:
                buckets[key] = []
        for key, items in buckets.items():
            groups.append({
                "key": key, "label": key,
                "count": counts.get(key, len(items)),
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
        rows = db.q(f"SELECT id, title FROM docs WHERE {db.ALIVE} AND id IN (" +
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
             db.q(f"SELECT kind, COUNT(*) c FROM docs WHERE {db.ALIVE} "
                  "GROUP BY kind ORDER BY c DESC")]
    # 专题从 families 表出（而不是 docs.family 分组）：
    # 这样才能带上 id / 类型，前端点进去能到专题页；
    # 且空专题（刚建还没传东西）也能出现在侧栏里。
    from . import families as _fam
    try:
        fam_rows = _fam.list_all()
        fam_list = [{"key": f["name"], "id": f["id"], "count": f["count"],
                     "kind": f["kind"]} for f in fam_rows]
        fam_list.sort(key=lambda x: (-x["count"], x["key"]))
    except Exception:
        # 老库还没跑完回填时退回旧逻辑，不让整个 /facets 挂掉
        fam_list = [{"key": r["family"], "count": r["c"]} for r in
                    db.q(f"SELECT family, COUNT(*) c FROM docs WHERE family<>'' AND {db.ALIVE} "
                         "GROUP BY family ORDER BY c DESC, family LIMIT 300")]
    families = fam_list
    batches = [{"key": r["batch"], "count": r["c"]} for r in
               db.q(f"SELECT batch, COUNT(*) c FROM docs WHERE batch<>'' AND {db.ALIVE} "
                    "GROUP BY batch ORDER BY c DESC, batch LIMIT 300")]
    years = [{"key": r["year"], "count": r["c"]} for r in
             db.q(f"SELECT year, COUNT(*) c FROM docs WHERE year<>'' AND {db.ALIVE} "
                  "GROUP BY year ORDER BY year DESC LIMIT 40")]
    tags: dict[str, int] = {}
    import json as _json
    for r in db.q(f"SELECT tags FROM docs WHERE tags<>'[]' AND {db.ALIVE}"):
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