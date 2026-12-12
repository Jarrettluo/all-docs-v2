"""SQLite 数据层：文档、页码文本、检索块、合集、阅读进度。"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from typing import Any, Iterable

DATA_DIR = os.environ.get("VAULT_DATA", "/home/ubuntu/all-docs-v2/data")
DB_PATH = os.path.join(DATA_DIR, "vault.db")

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS docs (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'other',
  doc_no TEXT DEFAULT '',
  family TEXT DEFAULT '',
  batch TEXT DEFAULT '',
  tags TEXT DEFAULT '[]',
  year TEXT DEFAULT '',
  publisher TEXT DEFAULT '',
  mime TEXT DEFAULT '',
  ext TEXT DEFAULT '',
  size INTEGER DEFAULT 0,
  sha256 TEXT UNIQUE,
  stored TEXT DEFAULT '',
  thumb TEXT DEFAULT '',
  page_count INTEGER DEFAULT 0,
  char_count INTEGER DEFAULT 0,
  status TEXT DEFAULT 'pending',
  error TEXT DEFAULT '',
  note TEXT DEFAULT '',
  ocr INTEGER DEFAULT 0,
  blocks TEXT DEFAULT '',
  meta TEXT DEFAULT '{}',
  created_at TEXT DEFAULT '',
  updated_at TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_docs_kind ON docs(kind);
CREATE INDEX IF NOT EXISTS idx_docs_family ON docs(family);
CREATE INDEX IF NOT EXISTS idx_docs_batch ON docs(batch);
CREATE INDEX IF NOT EXISTS idx_docs_created ON docs(created_at);

CREATE TABLE IF NOT EXISTS pages (
  doc_id TEXT NOT NULL,
  page INTEGER NOT NULL,
  text TEXT DEFAULT '',
  PRIMARY KEY (doc_id, page)
);

CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  doc_id TEXT NOT NULL,
  page INTEGER DEFAULT 0,
  text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);

CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(
  doc_id UNINDEXED,
  page UNINDEXED,
  tokens,
  tokenize="unicode61 remove_diacritics 2"
);

CREATE TABLE IF NOT EXISTS collections (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  note TEXT DEFAULT '',
  created_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS collection_docs (
  collection_id TEXT NOT NULL,
  doc_id TEXT NOT NULL,
  seq INTEGER DEFAULT 0,
  PRIMARY KEY (collection_id, doc_id)
);

CREATE TABLE IF NOT EXISTS progress (
  doc_id TEXT PRIMARY KEY,
  page INTEGER DEFAULT 1,
  pct REAL DEFAULT 0,
  scroll REAL DEFAULT 0,
  updated_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  doc_id TEXT NOT NULL,
  kind TEXT DEFAULT 'parse',
  state TEXT DEFAULT 'queued',
  message TEXT DEFAULT '',
  created_at TEXT DEFAULT ''
);
"""


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def get_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        os.makedirs(DATA_DIR, exist_ok=True)
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA foreign_keys=ON")
        with _lock:
            _conn.executescript(SCHEMA)
    return _conn


def q(sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
    with _lock:
        cur = get_conn().execute(sql, tuple(args))
        return cur.fetchall()


def q1(sql: str, args: Iterable[Any] = ()) -> sqlite3.Row | None:
    rows = q(sql, args)
    return rows[0] if rows else None


def ex(sql: str, args: Iterable[Any] = ()) -> None:
    with _lock:
        c = get_conn()
        c.execute(sql, tuple(args))
        c.commit()


def exmany(sql: str, rows: Iterable[Iterable[Any]]) -> None:
    with _lock:
        c = get_conn()
        c.executemany(sql, [tuple(r) for r in rows])
        c.commit()


def row_to_doc(row: sqlite3.Row, *, with_text: bool = False) -> dict:
    d = dict(row)
    try:
        d["tags"] = json.loads(d.get("tags") or "[]")
    except Exception:
        d["tags"] = []
    try:
        d["meta"] = json.loads(d.get("meta") or "{}")
    except Exception:
        d["meta"] = {}
    d.pop("blocks", None)
    if with_text:
        d.pop("stored", None)
    return d


def doc_by_id(doc_id: str) -> dict | None:
    r = q1("SELECT * FROM docs WHERE id=?", (doc_id,))
    return dict(r) if r else None


def fts_insert(doc_id: str, page: int, tokens: str) -> None:
    ex("INSERT INTO fts(doc_id, page, tokens) VALUES(?,?,?)", (doc_id, page, tokens))


def fts_clear(doc_id: str) -> None:
    ex("DELETE FROM fts WHERE doc_id=?", (doc_id,))


def replace_chunks(doc_id: str, chunks: list[tuple[int, str]]) -> None:
    """chunks: [(page, text)]"""
    ex("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
    exmany("INSERT INTO chunks(doc_id,page,text) VALUES(?,?,?)",
           [(doc_id, p, t) for p, t in chunks if t.strip()])


def set_status(doc_id: str, status: str, error: str = "") -> None:
    ex("UPDATE docs SET status=?, error=?, updated_at=? WHERE id=?",
       (status, error or "", now(), doc_id))


def stats() -> dict:
    total = q1("SELECT COUNT(*) c, COALESCE(SUM(size),0) s FROM docs") 
    kinds = {r["kind"]: r["c"] for r in q("SELECT kind, COUNT(*) c FROM docs GROUP BY kind")}
    families = q1("SELECT COUNT(DISTINCT family) c FROM docs WHERE family<>''")
    batches = q1("SELECT COUNT(DISTINCT batch) c FROM docs WHERE batch<>''")
    pages = q1("SELECT COALESCE(SUM(page_count),0) c FROM docs")
    chars = q1("SELECT COALESCE(SUM(char_count),0) c FROM docs")
    return {
        "docs": total["c"] if total else 0,
        "bytes": total["s"] if total else 0,
        "kinds": kinds,
        "families": families["c"] if families else 0,
        "batches": batches["c"] if batches else 0,
        "pages": pages["c"] if pages else 0,
        "chars": chars["c"] if chars else 0,
    }