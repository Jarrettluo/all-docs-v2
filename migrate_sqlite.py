#!/usr/bin/env python3
"""把旧版 SQLite + 本地文件迁移到 PostgreSQL + 对象存储。

用法：
  python3 migrate_sqlite.py [--sqlite /path/vault.db] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import db, service, store  # noqa: E402


def rows(c: sqlite3.Connection, sql: str, args=()) -> list[dict]:
    c.row_factory = sqlite3.Row
    return [dict(r) for r in c.execute(sql, args).fetchall()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sqlite", default="/home/ubuntu/all-docs-v2/data/vault.db")
    ap.add_argument("--files", default="/home/ubuntu/all-docs-v2/data/files")
    ap.add_argument("--thumbs", default="/home/ubuntu/all-docs-v2/data/thumbs")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(args.sqlite):
        print(f"找不到 SQLite: {args.sqlite}")
        return 1

    print("PostgreSQL:", db.health())
    print("存储:", store.health())
    db.init()
    if not args.dry_run:
        print("确保桶存在（新建=%s）" % store.ensure_bucket())

    c = sqlite3.connect(args.sqlite)
    docs = rows(c, "SELECT * FROM docs ORDER BY created_at")
    print(f"待迁移文档: {len(docs)}")

    ok = skipped = failed = 0
    for d in docs:
        did = d["id"]
        stored = d.get("stored") or ""
        src = os.path.join(args.files, stored) if stored else ""

        if db.doc_by_id(did):
            print(f"  跳过（已存在）: {d['title'][:40]}")
            skipped += 1
            continue

        if not src or not os.path.exists(src):
            print(f"  ✗ 源文件缺失: {stored}")
            failed += 1
            continue

        if args.dry_run:
            print(f"  [dry] {d['title'][:40]} -> docs/{stored}")
            ok += 1
            continue

        try:
            # 1) 原文件上传对象存储
            mime = d.get("mime") or "application/octet-stream"
            store.put_file(src, service.object_key(stored), mime)

            # 2) 缩略图上传
            thumb_src = os.path.join(args.thumbs, f"{did}.jpg")
            thumb = ""
            if os.path.exists(thumb_src):
                store.put_file(thumb_src, service.thumb_key(did), "image/jpeg")
                thumb = f"{did}.jpg"

            # 3) 文档记录
            db.ex(
                "INSERT INTO docs(id,title,kind,doc_no,family,batch,tags,year,publisher,mime,ext,"
                "size,sha256,stored,thumb,page_count,char_count,status,error,note,ocr,blocks,meta,"
                "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (did, d["title"], d.get("kind") or "other", d.get("doc_no") or "",
                 d.get("family") or "", d.get("batch") or "", d.get("tags") or "[]",
                 d.get("year") or "", d.get("publisher") or "", mime, d.get("ext") or "",
                 int(d.get("size") or 0), d.get("sha256"), stored, thumb,
                 int(d.get("page_count") or 0), int(d.get("char_count") or 0),
                 d.get("status") or "ready", d.get("error") or "", d.get("note") or "",
                 int(d.get("ocr") or 0), d.get("blocks") or "", d.get("meta") or "{}",
                 d.get("created_at") or db.now(), d.get("updated_at") or db.now()),
            )

            # 4) 分页文本
            pages = rows(c, "SELECT page, text FROM pages WHERE doc_id=? ORDER BY page", (did,))
            if pages:
                db.exmany("INSERT INTO pages(doc_id,page,text) VALUES(?,?,?)",
                          [(did, p["page"], p["text"] or "") for p in pages])

            # 5) 检索块（重新分词，写 tokens）
            from app.parse import tokenize
            chunks = rows(c, "SELECT page, text FROM chunks WHERE doc_id=? ORDER BY page", (did,))
            db.replace_chunks(did, [(ch["page"], ch["text"] or "") for ch in chunks])
            del tokenize

            # 6) 阅读进度
            pg = rows(c, "SELECT * FROM progress WHERE doc_id=?", (did,))
            for p in pg:
                db.ex("INSERT INTO progress(doc_id,page,pct,scroll,updated_at) VALUES(?,?,?,?,?)",
                      (did, int(p["page"] or 1), float(p["pct"] or 0),
                       float(p["scroll"] or 0), p.get("updated_at") or db.now()))

            # 7) 本地缓存一份，省得马上再下载
            cache = os.path.join(service.FILES_DIR, stored)
            if not os.path.exists(cache):
                try:
                    os.link(src, cache)
                except OSError:
                    import shutil
                    shutil.copy2(src, cache)

            print(f"  ✓ {d['title'][:40]}  ({len(pages)} 页, {len(chunks)} 块)")
            ok += 1
        except Exception as e:
            print(f"  ✗ {d['title'][:40]}: {type(e).__name__}: {e}")
            failed += 1

    # 合集
    colls = rows(c, "SELECT * FROM collections")
    for co in colls:
        if db.q1("SELECT 1 FROM collections WHERE id=?", (co["id"],)):
            continue
        if args.dry_run:
            continue
        db.ex("INSERT INTO collections(id,name,note,created_at) VALUES(?,?,?,?)",
              (co["id"], co["name"], co.get("note") or "", co.get("created_at") or db.now()))
        for cd in rows(c, "SELECT * FROM collection_docs WHERE collection_id=?", (co["id"],)):
            db.ex("INSERT INTO collection_docs(collection_id,doc_id,seq) VALUES(?,?,?) "
                  "ON CONFLICT DO NOTHING",
                  (cd["collection_id"], cd["doc_id"], int(cd.get("seq") or 0)))
    print(f"合集: {len(colls)}")

    print(f"\n完成：成功 {ok}，跳过 {skipped}，失败 {failed}")
    print("PostgreSQL stats:", db.stats())
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    sys.exit(main())