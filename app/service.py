"""入库流水线：保存 → 去重 → 解析 → 切片 → 索引 → 缩略图 → 元数据推断。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Iterable

from . import db, parse

FILES_DIR = os.path.join(db.DATA_DIR, "files")
THUMB_DIR = os.path.join(db.DATA_DIR, "thumbs")
os.makedirs(FILES_DIR, exist_ok=True)
os.makedirs(THUMB_DIR, exist_ok=True)

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ingest")

DOC_NO = re.compile(
    r"((?:GB|GBT|GBZ|JB|HG|YY|ISO|IEC|IEEE|SJ|QB|DB|CJ|JG|TB|DL|YD|CECS)"
    r"\s?/?\s?T?\s?\d+(?:\.\d+)*(?:\s?[-—:]\s?\d{4})?"
    r"|(?:CN|ZL|US|EP|WO)\s?\d{7,}(?:\.\d)?[A-Z]?)", re.I)
YEAR = re.compile(r"(?:19|20)\d{2}")

# 系列后缀：第N讲 / 上中下 / (1) / Lesson 3 / L2 / Unit 4 / v1.2 / 2024版
SERIES_SUFFIX = re.compile(
    r"[\s_\-—·]*(?:"
    r"第[一二三四五六七八九十百零\d]{1,3}[讲章节课时篇部分册]"
    r"|[（(][一二三四五六七八九十\d]{1,3}[）)]"
    r"|[（(][上中下][）)]"
    r"|lesson\s?\d+|unit\s?\d+|chapter\s?\d+|part\s?\d+"
    r"|L\d{1,2}|No\.?\s?\d{1,3}"
    r"|(?:19|20)\d{6}"                 # 20261210
    r"|(?:19|20)\d{2}[-_.](?:0?[1-9]|1[0-2])[-_.](?:0?[1-9]|[12]\d|3[01])"  # 2026-12-10
    r"|[\s_\-]\d{1,2}"
    r"|v\d+(?:\.\d+)*"
    r"|(?:19|20)\d{2}\s*年?\s*版?"
    r"|终稿|修订稿|定稿|最终版|初稿|完整版|精简版|final|draft"
    r")\s*$", re.I)

KEYWORD_KIND = [
    (r"专利|patent|权利要求|说明书|发明|实用新型|外观设计", "patent"),
    (r"标准|GB/?T|GB\s?\d|ISO|IEC|规范|技术要求|检验规则", "standard"),
    (r"课件|讲义|培训|教程|课程|lesson|course|幻灯片|课件包", "courseware"),
    (r"合同|协议|contract|agreement", "contract"),
    (r"报告|白皮书|report|whitepaper", "report"),
    (r"手册|指南|manual|guide|说明", "manual"),
]


def guess_kind(title: str, ext: str, text: str = "") -> str:
    base = f"{title} {text[:2000]}"
    for pat, kind in KEYWORD_KIND:
        if re.search(pat, base, re.I):
            return kind
    return parse.KIND_BY_EXT.get(ext, "other")


def guess_meta(title: str, text: str) -> dict:
    m = DOC_NO.search(title)
    doc_no = (m.group(1).replace(" ", "") if m else "")
    # 编号只在标题里才算数，避免正文引用别人的专利号/标准号
    year = ""
    ym = YEAR.search(title) or YEAR.search(text[:3000])
    if ym:
        year = ym.group(0)
    return {"doc_no": doc_no.upper() if doc_no else "", "year": year}


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def submit_parse(doc_id: str) -> None:
    _pool.submit(_parse_job, doc_id)


def _parse_job(doc_id: str) -> None:
    row = db.doc_by_id(doc_id)
    if not row:
        return
    path = os.path.join(FILES_DIR, row["stored"])
    db.set_status(doc_id, "parsing")
    try:
        data = parse.extract(path, row["ext"])
        pages = data.get("pages") or []
        blocks = data.get("blocks") or []
        meta = data.get("meta") or {}
        chars = sum(len(t) for _, t in pages)

        db.ex("DELETE FROM pages WHERE doc_id=?", (doc_id,))
        db.exmany("INSERT INTO pages(doc_id,page,text) VALUES(?,?,?)",
                  [(doc_id, p, t) for p, t in pages])
        chunks = [(p, t) for p, t in pages if t.strip()]
        db.replace_chunks(doc_id, chunks)
        db.fts_clear(doc_id)
        for p, t in chunks:
            db.fts_insert(doc_id, p, parse.tokenize(t))

        # 缩略图
        thumb = ""
        dst = os.path.join(THUMB_DIR, f"{doc_id}.jpg")
        if parse.make_thumb(path, row["ext"], dst):
            thumb = f"{doc_id}.jpg"

        # 元数据
        text_head = "\n".join(t for _, t in pages[:4])[:6000]
        guessed = guess_meta(row["title"], text_head)
        meta_obj = dict(json.loads(row.get("meta") or "{}"))
        meta_obj.update({k: v for k, v in meta.items() if v not in ("", None)})
        meta_obj.update(guessed)
        blocks_json = json.dumps(blocks[:4000], ensure_ascii=False)

        family = row.get("family") or _guess_family(row["title"], guessed["doc_no"])
        batch = row.get("batch") or ""
        tags = json.loads(row.get("tags") or "[]")
        if not tags:
            tags = _guess_tags(row["title"], text_head, row["kind"])

        db.ex(
            "UPDATE docs SET status='ready', error='', page_count=?, char_count=?, thumb=?, "
            "meta=?, blocks=?, doc_no=?, year=?, family=?, batch=?, tags=?, ocr=?, updated_at=? "
            "WHERE id=?",
            (len(pages), chars, thumb, json.dumps(meta_obj, ensure_ascii=False), blocks_json,
             guessed["doc_no"], guessed["year"], family, batch,
             json.dumps(tags, ensure_ascii=False), data.get("ocr", 0), db.now(), doc_id))
    except Exception as e:
        db.set_status(doc_id, "failed", f"{type(e).__name__}: {e}")


STANDARD_NO = re.compile(
    r"^\s*((?:GB|GBT|GBZ|JB|HG|YY|ISO|IEC|IEEE|SJ|QB|DB|CJ|JG|TB|DL|YD|CECS)\s?/?\s?T?\s?"
    r"\d+(?:\.\d+)*)", re.I)


def _guess_family(title: str, doc_no: str = "") -> str:
    t = re.sub(r"\.(pdf|docx?|pptx?|xlsx?|txt|md|rtf|csv)$", "", title, flags=re.I).strip()
    t = re.sub(r"^[\[【(（]?\d{1,3}[\]】)）.、\s]+", "", t)
    # 专利：按专利号归组
    pm = re.match(r"^\s*((?:CN|ZL|US|EP|WO)\s?\d{7,}(?:\.\d)?[A-Z]?)", doc_no or "", re.I) or \
         re.match(r"^\s*((?:CN|ZL|US|EP|WO)\s?\d{7,}(?:\.\d)?[A-Z]?)", t, re.I)
    if pm:
        return pm.group(1).upper()
    # 标准：按标准号（不含年份）归组，使不同版本聚在同一组
    sm = STANDARD_NO.match(doc_no or "") or STANDARD_NO.match(t)
    if sm:
        return re.sub(r"\s+", " ", sm.group(1).upper())
    prev = None
    while prev != t:
        prev = t
        t = SERIES_SUFFIX.sub("", t).strip()
        if len(t) < 4:
            t = prev
            break
    t = re.sub(r"[\s_\-]+$", "", t).strip()
    return t[:80] or title[:80]


def _guess_tags(title: str, text: str, kind: str) -> list[str]:
    tags: list[str] = []
    label = parse.KIND_LABEL.get(kind)
    if label:
        tags.append(label)
    for pat, kw in [(r"专利|权利要求|发明|实用新型|外观设计", "专利"),
                    (r"GB/?T|GB\s?\d|ISO|IEC|标准|规范|技术要求", "标准"),
                    (r"课件|培训|讲义|教程", "培训"),
                    (r"合同|协议", "合同"), (r"安全", "安全"),
                    (r"数据湖|数仓|数据|湖仓", "数据"),
                    (r"AI|人工智能|大模型|智能体|Agent", "AI"),
                    (r"汽车|车辆|整车|智驾", "汽车")]:
        if re.search(pat, title, re.I):
            tags.append(kw)
    return list(dict.fromkeys(tags))[:6]


def save_upload(filename: str, stream, extra: dict | None = None) -> dict:
    """stream: 文件对象（已支持 .read()）"""
    extra = extra or {}
    base = os.path.basename(filename or "未命名")
    ext = base.rsplit(".", 1)[-1].lower() if "." in base else ""
    doc_id = db.new_id()
    stored = f"{doc_id}.{ext}" if ext else f"{doc_id}.bin"
    path = os.path.join(FILES_DIR, stored)
    h = hashlib.sha256()
    size = 0
    with open(path, "wb") as f:
        while True:
            chunk = stream.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
            f.write(chunk)
    digest = h.hexdigest()

    exist = db.q1("SELECT id, title FROM docs WHERE sha256=?", (digest,))
    if exist:
        os.unlink(path)
        return {"duplicate": True, "id": exist["id"], "title": exist["title"]}

    title = extra.get("title") or os.path.splitext(base)[0]
    kind = extra.get("kind") or parse.KIND_BY_EXT.get(ext, "other")
    family = extra.get("family") or ""   # 留空则解析完成后自动推断
    tags = extra.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in re.split(r"[,，;；]", tags) if t.strip()]

    meta = {"filename": base}
    db.ex(
        "INSERT INTO docs(id,title,kind,family,batch,tags,year,publisher,mime,ext,size,sha256,"
        "stored,status,meta,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (doc_id, title, kind, family, extra.get("batch", ""), json.dumps(tags, ensure_ascii=False),
         extra.get("year", ""), extra.get("publisher", ""), extra.get("mime", ""), ext, size,
         digest, stored, "pending", json.dumps(meta, ensure_ascii=False), db.now(), db.now()))
    submit_parse(doc_id)
    return {"id": doc_id, "duplicate": False, "title": title, "size": size}


def save_local_path(path: str, extra: dict | None = None) -> dict:
    with open(path, "rb") as f:
        return save_upload(os.path.basename(path), f, extra)


def delete_doc(doc_id: str) -> bool:
    row = db.doc_by_id(doc_id)
    if not row:
        return False
    for p in (os.path.join(FILES_DIR, row.get("stored") or ""),
              os.path.join(THUMB_DIR, f"{doc_id}.jpg")):
        try:
            if p and os.path.exists(p):
                os.unlink(p)
        except Exception:
            pass
    db.fts_clear(doc_id)
    for t in ("pages", "chunks", "progress", "collection_docs", "jobs"):
        db.ex(f"DELETE FROM {t} WHERE doc_id=?", (doc_id,))
    db.ex("DELETE FROM docs WHERE id=?", (doc_id,))
    return True


def reindex_all() -> int:
    rows = db.q("SELECT id FROM docs")
    for r in rows:
        db.set_status(r["id"], "pending")
        submit_parse(r["id"])
    return len(rows)