"""检索：FTS5 切词查询 + 原文高亮片段 + 成组聚合。"""
from __future__ import annotations

import math
import re
from typing import Any

import jieba

from . import db
from .parse import CJK, tokenize

WORD = re.compile(r"[A-Za-z0-9_\-.]+|[\u4e00-\u9fff]+")


def _fts_query(q: str) -> str:
    """把用户输入变成 FTS5 查询串（词之间 AND，中文长词拆二元组 OR）。"""
    q = (q or "").strip()
    if not q:
        return ""
    parts: list[str] = []
    for raw in WORD.findall(q):
        if CJK.search(raw):
            if len(raw) <= 2:
                parts.append(f'"{raw}"')
            else:
                # 长中文串：至少命中其中一个二元组即可（召回优先）
                bigrams = [raw[i:i + 2] for i in range(len(raw) - 1)]
                parts.append("(" + " OR ".join(f'"{b}"' for b in dict.fromkeys(bigrams)) + ")")
        else:
            parts.append(f'"{raw.lower()}"')
    return " AND ".join(parts)


def _terms(q: str) -> list[str]:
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


def _snippet(text: str, terms: list[str], width: int = 96) -> tuple[str, int]:
    """返回（高亮片段, 命中次数）。"""
    if not text:
        return "", 0
    low = text.lower()
    hits: list[tuple[int, int, str]] = []
    for t in terms:
        if not t:
            continue
        start = 0
        t_low = t.lower()
        while True:
            i = low.find(t_low, start)
            if i < 0:
                break
            hits.append((i, i + len(t), text[i:i + len(t)]))
            start = i + max(len(t), 1)
            if len(hits) > 400:
                break
    if not hits:
        head = re.sub(r"\s+", " ", text[:width * 2]).strip()
        return head, 0
    hits.sort(key=lambda h: h[0])
    # 选命中密度最高的窗口
    best_i, best_n = 0, -1
    for idx, (pos, _, _) in enumerate(hits):
        n = sum(1 for p, e, _ in hits if pos <= p < pos + width * 2)
        if n > best_n:
            best_i, best_n = idx, n
    center = hits[best_i][0]
    lo = max(0, center - width)
    hi = min(len(text), center + width)
    frag = text[lo:hi]
    # 高亮
    for t in sorted(set(terms), key=len, reverse=True):
        if not t:
            continue
        frag = re.sub(re.escape(t), lambda m: f"<mark>{m.group(0)}</mark>", frag, flags=re.I)
    frag = re.sub(r"\s+", " ", frag)
    prefix = "…" if lo > 0 else ""
    suffix = "…" if hi < len(text) else ""
    return prefix + frag + suffix, len(hits)


def search(q: str = "", kind: str = "", family: str = "", batch: str = "",
           tag: str = "", year: str = "", group: str = "family",
           sort: str = "new", limit: int = 60, offset: int = 0) -> dict:
    terms = _terms(q)
    fq = _fts_query(q)
    doc_hits: dict[str, dict[str, Any]] = {}
    # 原始查询串（用于短语加权）
    raw_terms = [t for t in WORD.findall(q or "") if t.strip()]

    if fq:
        try:
            rows = db.q(
                "SELECT doc_id, page, bm25(fts) AS rank FROM fts WHERE fts MATCH ? "
                "ORDER BY rank LIMIT 4000", (fq,))
        except Exception:
            rows = []
        if not rows and terms:
            # 退化为逐词 OR，提升召回
            alt = " OR ".join(f'"{t}"' for t in terms[:12])
            try:
                rows = db.q(
                    "SELECT doc_id, page, bm25(fts) AS rank FROM fts WHERE fts MATCH ? "
                    "ORDER BY rank LIMIT 4000", (alt,))
            except Exception:
                rows = []
        for r in rows:
            d = doc_hits.setdefault(r["doc_id"], {"pages": {}, "rank": 0.0, "phrase": 0})
            d["pages"][r["page"]] = d["pages"].get(r["page"], 0) + 1
            d["rank"] += abs(float(r["rank"] or 0))

    # 短语/标题加权：完整词串命中者优先
    if q and doc_hits:
        for doc_id, d in doc_hits.items():
            hit_pages = list(d["pages"].keys())[:20]
            score = 0
            for p in hit_pages:
                row = db.q1("SELECT text FROM chunks WHERE doc_id=? AND page=?", (doc_id, p))
                if not row:
                    continue
                txt = (row["text"] or "").lower()
                for rt in raw_terms:
                    if len(rt) >= 2 and rt.lower() in txt:
                        score += 3 * txt.count(rt.lower())
            title_row = db.q1("SELECT title FROM docs WHERE id=?", (doc_id,))
            if title_row:
                tl = (title_row["title"] or "").lower()
                for rt in raw_terms:
                    if rt.lower() in tl:
                        score += 12
            d["phrase"] = score

    # 过滤条件
    where, args = [], []
    if kind:
        where.append("kind=?")
        args.append(kind)
    if family:
        where.append("family=?")
        args.append(family)
    if batch:
        where.append("batch=?")
        args.append(batch)
    if year:
        where.append("year=?")
        args.append(year)
    if tag:
        where.append("tags LIKE ?")
        args.append(f'%"{tag}"%')
    if q and doc_hits:
        ids = list(doc_hits.keys())
        where.append("id IN (" + ",".join("?" * len(ids)) + ")")
        args.extend(ids)
    elif q and not doc_hits:
        return {"q": q, "total": 0, "docs": [], "groups": [], "took": 0,
                "terms": terms, "total_hits": 0}

    sql = "SELECT * FROM docs"
    if where:
        sql += " WHERE " + " AND ".join(where)
    rows = db.q(sql + " ORDER BY created_at DESC", args)
    docs = []
    for r in rows:
        d = db.row_to_doc(r)
        hit = doc_hits.get(d["id"])
        d["hit_count"] = sum(hit["pages"].values()) if hit else 0
        d["hit_pages"] = sorted(hit["pages"].keys())[:12] if hit else []
        d["score"] = (hit["phrase"] if hit else 0) + d["hit_count"] * 0.5
        docs.append(d)

    # 生成摘要片段
    if q:
        for d in docs[:max(limit, 40)]:
            pages = d.get("hit_pages") or []
            best_text, best_n, best_page = "", 0, 0
            for p in pages[:6]:
                row = db.q1("SELECT text FROM chunks WHERE doc_id=? AND page=?", (d["id"], p))
                if not row:
                    continue
                frag, n = _snippet(row["text"], terms)
                if n > best_n:
                    best_text, best_n, best_page = frag, n, p
            if not best_text:
                row = db.q1("SELECT text FROM chunks WHERE doc_id=? ORDER BY page LIMIT 1", (d["id"],))
                if row:
                    best_text, _ = _snippet(row["text"][:600], terms)
            d["snippet"] = best_text
            d["snippet_page"] = best_page
        docs.sort(key=lambda x: (-x.get("score", 0), -x["hit_count"], x["title"]))
    else:
        for d in docs:
            d["snippet"] = ""
        # 浏览态排序（检索态始终相关度优先）
        if sort == "title":
            docs.sort(key=lambda x: x["title"])
        elif sort == "pages":
            docs.sort(key=lambda x: -(x.get("page_count") or 0))
        elif sort == "size":
            docs.sort(key=lambda x: -(x.get("size") or 0))

    total = len(docs)
    page_docs = docs[offset:offset + limit]

    # 成组
    groups = []
    if group in ("family", "batch", "kind", "year"):
        buckets: dict[str, list] = {}
        for d in docs:
            key = d.get(group) or "未归类"
            buckets.setdefault(key, []).append(d)
        for key, items in buckets.items():
            groups.append({
                "key": key,
                "label": key,
                "count": len(items),
                "hit_count": sum(i["hit_count"] for i in items),
                "kinds": sorted({i["kind"] for i in items}),
                "docs": items[:24],
            })
        groups.sort(key=lambda g: (-g["count"], g["label"] == "未归类", g["label"]))

    return {
        "q": q, "terms": terms, "total": total, "total_hits": sum(d["hit_count"] for d in docs),
        "docs": page_docs, "groups": groups,
        "group": group, "took": 0,
    }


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
    for r in db.q("SELECT tags FROM docs WHERE tags<>'[]'"):
        try:
            for t in __import__("json").loads(r["tags"]):
                tags[t] = tags.get(t, 0) + 1
        except Exception:
            pass
    tag_list = sorted(({"key": k, "count": v} for k, v in tags.items()),
                      key=lambda x: -x["count"])[:120]
    return {"kinds": kinds, "families": families, "batches": batches,
            "years": years, "tags": tag_list,
            "groups": [{"key": "family", "label": "课件/专题"}, {"key": "batch", "label": "批次"},
                       {"key": "kind", "label": "类型"}, {"key": "year", "label": "年份"}]}