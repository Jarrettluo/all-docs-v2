"""入库流水线：保存 → 去重 → 解析 → 切片 → 索引 → 缩略图 → 元数据推断。

存储策略：
  - 原文件与缩略图存对象存储（MinIO / 华为云 OBS，boto3 统一接口）
  - 本地只做解析/渲染用的缓存（可随时删除，删了会重新拉取）
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import db, families, parse, store

# 本地缓存目录（原文件、缩略图临时副本），非持久数据
CACHE_DIR = os.environ.get("VAULT_CACHE", "/home/ubuntu/all-docs-v2/cache")
FILES_DIR = os.path.join(CACHE_DIR, "files")
THUMB_DIR = os.path.join(CACHE_DIR, "thumbs")
# Office → PDF 的转换缓存（PPT/Word/Excel 的「原文版面」预览用）
PREVIEW_DIR = os.path.join(CACHE_DIR, "preview")
os.makedirs(FILES_DIR, exist_ok=True)
os.makedirs(THUMB_DIR, exist_ok=True)
os.makedirs(PREVIEW_DIR, exist_ok=True)

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ingest")
_file_locks: dict[str, threading.Lock] = {}
_file_locks_lock = threading.Lock()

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
    r"|(?:19|20)\d{6}"
    r"|(?:19|20)\d{2}[-_.](?:0?[1-9]|1[0-2])[-_.](?:0?[1-9]|[12]\d|3[01])"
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


# ---------- 对象存储键 ----------

def object_key(stored: str) -> str:
    return f"docs/{stored}"


def thumb_key(doc_id: str) -> str:
    return f"thumbs/{doc_id}.jpg"


def _lock_for(name: str) -> threading.Lock:
    with _file_locks_lock:
        if name not in _file_locks:
            _file_locks[name] = threading.Lock()
        return _file_locks[name]


def local_path(row: dict) -> str:
    """取得本地可解析的副本（缓存优先，缺失则从对象存储拉取）。"""
    stored = row.get("stored") or ""
    dst = os.path.join(FILES_DIR, stored)
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        return dst
    with _lock_for(stored):
        if os.path.exists(dst) and os.path.getsize(dst) > 0:
            return dst
        os.makedirs(FILES_DIR, exist_ok=True)
        tmp = dst + ".part"
        try:
            store.download_to(object_key(stored), tmp)
            os.replace(tmp, dst)
        finally:
            if os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
    return dst


def image_bytes(row: dict) -> bytes | None:
    """图片类文档的原图字节（本地缓存优先，缺失从对象存储取）。"""
    try:
        path = local_path(row)
    except Exception:
        return None
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def local_thumb(doc_id: str) -> str | None:
    dst = os.path.join(THUMB_DIR, f"{doc_id}.jpg")
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        return dst
    try:
        store.download_to(thumb_key(doc_id), dst)
        return dst
    except Exception:
        return None


# 需要「原文版面」预览的格式（能靠 LibreOffice 忠实地转成 PDF）
PREVIEW_EXTS = {"pptx", "ppt", "dps", "docx", "doc", "xlsx", "xls", "csv"}


def preview_pdf_path(row: dict) -> str | None:
    """把 Office 文档转成 PDF 并缓存，返回 PDF 路径。

    PPT 的文本抽取意义不大（一页几句话，排版全丢），
    真正的价值是「看到原样」。转成 PDF 后就能复用现成的
    PDF 逐页渲染 + 文本层 + 目录，不用为每种格式单独写渲染器。
    """
    ext = (row.get("ext") or "").lower()
    if ext == "pdf":
        return local_path(row)
    if ext not in PREVIEW_EXTS:
        return None

    doc_id = row["id"]
    cached = os.path.join(PREVIEW_DIR, f"{doc_id}.pdf")
    if os.path.exists(cached) and os.path.getsize(cached) > 0:
        return cached

    with _lock_for("preview:" + doc_id):
        if os.path.exists(cached) and os.path.getsize(cached) > 0:
            return cached
        try:
            src = local_path(row)
        except Exception:
            return None
        # 用文档 id 命名的临时目录，避免同名文件互相覆盖
        work = os.path.join(PREVIEW_DIR, doc_id)
        os.makedirs(work, exist_ok=True)
        # LibreOffice 按源文件名命名输出，复制成稳定名字
        staged = os.path.join(work, os.path.basename(src))
        try:
            if not os.path.exists(staged) or os.path.getsize(staged) == 0:
                import shutil
                shutil.copy2(src, staged)
        except Exception:
            return None
        got = parse.office_to_pdf(staged, work)
        if not got:
            return None
        try:
            os.replace(got, cached)
        except OSError:
            return got
        return cached


def submit_parse(doc_id: str) -> None:
    _pool.submit(_parse_job, doc_id)


def _parse_job(doc_id: str) -> None:
    row = db.doc_by_id(doc_id)
    if not row:
        return
    db.set_status(doc_id, "parsing")
    try:
        path = local_path(row)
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

        # 缩略图：本地生成后上传对象存储
        thumb = ""
        dst = os.path.join(THUMB_DIR, f"{doc_id}.jpg")
        if parse.make_thumb(path, row["ext"], dst):
            try:
                store.put_file(dst, thumb_key(doc_id), "image/jpeg")
                thumb = f"{doc_id}.jpg"
            except Exception:
                thumb = ""

        # 元数据
        text_head = "\n".join(t for _, t in pages[:4])[:6000]
        guessed = guess_meta(row["title"], text_head)
        meta_obj = dict(json.loads(row.get("meta") or "{}"))
        meta_obj.update({k: v for k, v in meta.items() if v not in ("", None)})
        meta_obj.update(guessed)
        blocks_json = json.dumps(blocks[:4000], ensure_ascii=False)
        excerpt = db.make_excerpt(blocks)

        # 专题归属。
        #
        # 关键变化：自动归组只在「专题已存在」时生效。
        # 以前 _guess_family() 猜出什么就直接写进 docs.family，
        # 于是传一份 GB/T 标准自动冒出「GB/T35273」专题、传一个测试文件
        # 多一个「测试」专题 —— 这类单篇伪专题没有任何归档价值，
        # 只会把侧栏和书架稀释掉。
        # 现在猜出来的名字先去 families 里查，有就挂上（日报类照旧自动归档），
        # 没有就留在「未归类」，等管理员建专题 —— 建专题是管理员的事。
        family, family_id = "", (row.get("family_id") or "").strip()
        if not family_id:
            guess = _guess_family(row["title"], guessed["doc_no"])
            if guess:
                fam = families.by_name(guess)
                if fam:
                    family_id = fam["id"]
                    family = fam["name"]
        else:
            fam = families.raw(family_id)
            family = fam["name"] if fam else ""
            if not fam:
                family_id = ""
        batch = row.get("batch") or ""
        tags = json.loads(row.get("tags") or "[]")
        if not tags:
            tags = _guess_tags(row["title"], text_head, row["kind"])

        db.ex(
            "UPDATE docs SET status='ready', error='', page_count=?, char_count=?, thumb=?, "
            "meta=?, blocks=?, excerpt=?, doc_no=?, year=?, family=?, family_id=?, batch=?, tags=?, ocr=?, updated_at=? "
            "WHERE id=?",
            (len(pages), chars, thumb, json.dumps(meta_obj, ensure_ascii=False), blocks_json,
             excerpt, guessed["doc_no"], guessed["year"], family, family_id, batch,
             json.dumps(tags, ensure_ascii=False), data.get("ocr", 0), db.now(), doc_id))
    except Exception as e:
        db.set_status(doc_id, "failed", f"{type(e).__name__}: {e}")


STANDARD_NO = re.compile(
    r"^\s*((?:GB|GBT|GBZ|JB|HG|YY|ISO|IEC|IEEE|SJ|QB|DB|CJ|JG|TB|DL|YD|CECS)\s?/?\s?T?\s?"
    r"\d+(?:\.\d+)*)", re.I)


def _guess_family(title: str, doc_no: str = "") -> str:
    t = re.sub(r"\.(pdf|docx?|pptx?|xlsx?|txt|md|rtf|csv)$", "", title, flags=re.I).strip()
    t = re.sub(r"^[\[【(（]?\d{1,3}[\]】)）.、\s]+", "", t)
    pm = re.match(r"^\s*((?:CN|ZL|US|EP|WO)\s?\d{7,}(?:\.\d)?[A-Z]?)", doc_no or "", re.I) or \
         re.match(r"^\s*((?:CN|ZL|US|EP|WO)\s?\d{7,}(?:\.\d)?[A-Z]?)", t, re.I)
    if pm:
        return pm.group(1).upper()
    sm = STANDARD_NO.match(doc_no or "") or STANDARD_NO.match(t)
    if sm:
        return re.sub(r"\s+", " ", sm.group(1).upper())
    # 只有「确实存在系列结构」的文件才自动归组（第01讲 / 日期 / 上中下 …）。
    # 否则返回空 → 归入「未归类」，避免每传一个随手文件就冒出一个单篇专题。
    stripped = t
    prev = None
    hit = False
    while prev != stripped:
        prev = stripped
        nxt = SERIES_SUFFIX.sub("", stripped).strip()
        if nxt != stripped:
            hit = True
        stripped = nxt
        if len(stripped) < 4:
            stripped = prev
            break
    if not hit:
        return ""
    stripped = re.sub(r"[\s_\-]+$", "", stripped).strip()
    return stripped[:80]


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


MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_MB", "200")) * 1024 * 1024

# 文件头魔数：只看扩展名等于「改个后缀就能绕过」。
# 有人把 .exe 改成 .pdf 传上来，解析器会报错但文件已经落进对象存储了，
# 等于把库当网盘用。这里在落盘前校验真实内容。
#
# 注意：不是所有格式都有稳定魔数（csv/txt/md 就是纯文本），
# 所以「没有规则」= 放行，只挡「有明确魔数但对不上」的。
_MAGIC: dict[str, tuple[bytes, ...]] = {
    "pdf": (b"%PDF",),
    # OOXML（docx/xlsx/pptx）本质是 zip
    "docx": (b"PK\x03\x04",), "xlsx": (b"PK\x03\x04",),
    "pptx": (b"PK\x03\x04",), "wps": (b"PK\x03\x04",),
    # 老版 Office 是 OLE 复合文档
    "doc": (b"\xd0\xcf\x11\xe0",), "xls": (b"\xd0\xcf\x11\xe0",),
    "ppt": (b"\xd0\xcf\x11\xe0",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",), "jpeg": (b"\xff\xd8\xff",),
    "gif": (b"GIF87a", b"GIF89a"),
    "bmp": (b"BM",),
    "webp": (b"RIFF",),          # RIFF....WEBP，下面再细查
    "tif": (b"II*\x00", b"MM\x00*"), "tiff": (b"II*\x00", b"MM\x00*"),
    "rtf": (b"{\\rtf",),
}


def _check_magic(path: str, ext: str) -> None:
    """校验文件真实内容与扩展名是否匹配。不匹配直接拒。"""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError:
        return
    # 空文件检查必须在「有无魔数规则」之前 ——
    # txt/csv/md 没有魔数规则，原来直接 return 了，
    # 于是一个 0 字节的 .txt 能正常入库（解析出 0 页、0 字，
    # 在书架上是张空卡片，还会占掉 sha256 让后续同名空文件被判重复）。
    if not head:
        raise ValueError("文件是空的")
    rules = _MAGIC.get(ext)
    if not rules:
        return
    if any(head.startswith(m) for m in rules):
        # webp 还要看第 8-12 字节是不是 WEBP
        if ext == "webp" and head[8:12] != b"WEBP":
            raise ValueError("文件内容不是有效的 WebP 图片")
        return
    raise ValueError(f"文件内容与后缀 .{ext} 不符，已拒绝（可能被改过后缀）")


def save_upload(filename: str, stream, extra: dict | None = None) -> dict:
    """stream: 文件对象（支持 .read()）。先落临时文件算哈希，再传对象存储。"""
    extra = extra or {}
    base = os.path.basename(filename or "未命名")
    ext = base.rsplit(".", 1)[-1].lower() if "." in base else ""

    # 扩展名白名单：只收自己解析器认识的类型，避免把服务器当网盘
    if ext not in parse.KIND_BY_EXT:
        raise ValueError(f"不支持的文件类型 .{ext or '(无扩展名)'}")
    doc_id = db.new_id()
    stored = f"{doc_id}.{ext}" if ext else f"{doc_id}.bin"

    fd, tmp = tempfile.mkstemp(dir=FILES_DIR, suffix=".up")
    h = hashlib.sha256()
    size = 0
    try:
        with os.fdopen(fd, "wb") as f:
            while True:
                chunk = stream.read(1 << 20)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise ValueError(
                        f"文件超过 {MAX_UPLOAD_BYTES // 1024 // 1024} MB 上限")
                h.update(chunk)
                f.write(chunk)
        digest = h.hexdigest()
        _check_magic(tmp, ext)

        # 查重只看存活文档。
        #
        # 坑：sha256 是 UNIQUE，回收站里的文档仍占着那个值。
        # 如果只查 "WHERE sha256=?"，会把回收站里的记录当成重复返回 ——
        # 用户拿到一个 id，点进去却 404（已删文档不返回）。
        # 所以：先查存活，再单独处理「只有回收站里有」的情况。
        exist = db.q1(
            f"SELECT id, title FROM docs WHERE sha256=? AND {db.ALIVE}", (digest,))
        if exist:
            return {"duplicate": True, "id": exist["id"], "title": exist["title"]}

        # 回收站里有同内容的 → 让位：把它的 sha256 置空（UNIQUE 允许多个 NULL），
        # 这样新文档能正常入库。回收站那份仍可恢复，只是恢复后没有 sha256。
        trashed = db.q1(
            "SELECT id FROM docs WHERE sha256=? AND COALESCE(deleted_at,'')<>''", (digest,))
        if trashed:
            db.ex("UPDATE docs SET sha256=NULL WHERE id=?", (trashed["id"],))

        mime = extra.get("mime") or parse.MIME_BY_EXT.get(ext, "application/octet-stream")
        store.put_file(tmp, object_key(stored), mime)

        # 缓存一份，稍后解析直接用
        cache = os.path.join(FILES_DIR, stored)
        try:
            os.replace(tmp, cache)
        except OSError:
            pass
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass

    title = extra.get("title") or os.path.splitext(base)[0]
    kind = extra.get("kind") or parse.KIND_BY_EXT.get(ext, "other")
    # 专题：只接受**已存在**的 family_id（或旧调用方仍按名字传的 family）。
    # 传进来的名字若不存在于 families 表，就当没填 —— 由解析后的自动归组去努力，
    # 或者落入「未归类」。上传界面已经改成下拉选择，正常不会走到这里。
    family, family_id = "", (extra.get("family_id") or "").strip()
    if family_id:
        fam = families.raw(family_id)
        if fam:
            family = fam["name"]
        else:
            family_id = ""
    if not family_id:
        want = (extra.get("family") or "").strip()
        if want:
            fam = families.by_name(want)
            if fam:
                family_id, family = fam["id"], fam["name"]
    tags = extra.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in re.split(r"[,，;；]", tags) if t.strip()]

    meta = {"filename": base}
    db.ex(
        "INSERT INTO docs(id,title,kind,family,family_id,batch,tags,year,publisher,mime,ext,size,sha256,"
        "stored,status,meta,owner_id,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (doc_id, title, kind, family, family_id, extra.get("batch", ""),
         json.dumps(tags, ensure_ascii=False),
         extra.get("year", ""), extra.get("publisher", ""), mime, ext, size,
         digest, stored, "pending", json.dumps(meta, ensure_ascii=False),
         extra.get("owner_id", "") or "", db.now(), db.now()))
    submit_parse(doc_id)
    return {"id": doc_id, "duplicate": False, "title": title, "size": size}


# ---------------- 版本历史 ----------------

VERSION_KEEP = int(os.environ.get("VERSION_KEEP", "10"))


def archive_current(doc_id: str, note: str = "") -> str:
    """把文档当前的文件归档成一个版本，返回版本 id。

    调用时机：替换文档内容之前。归档只记文件本身的副本，
    pages/chunks 不复制 —— 一整本书的页面文本可能有几十万字，
    存十几份纯浪费；需要看旧版全文时重新解析那一份即可。
    """
    row = db.doc_by_id(doc_id, include_deleted=True)
    if not row:
        return ""
    stored = row.get("stored") or ""
    if not stored:
        return ""

    vid = db.new_id()
    # 对象存储里复制一份：旧文件会被新上传覆盖掉同一个 key 吗？
    # 不会 —— 每次上传的 stored 是「新 doc_id + 扩展名」，
    # 但替换场景要沿用原 doc_id，所以这里必须先复制旧文件到版本 key。
    old_key = object_key(stored)
    ver_key = f"versions/{doc_id}/{vid}.{row.get('ext') or 'bin'}"
    try:
        store.copy(old_key, ver_key)
    except Exception:
        # 存储层没有 copy 就退化成「下载再上传」（大文件慢但可用）
        try:
            tmp = tempfile.mkstemp(dir=FILES_DIR, suffix=".ver")[1]
            store.download_to(old_key, tmp)
            store.put_file(tmp, ver_key, row.get("mime") or "application/octet-stream")
            os.unlink(tmp)
        except Exception:
            return ""

    db.ex(
        "INSERT INTO doc_versions(id,doc_id,stored,ext,mime,size,sha256,page_count,"
        "char_count,title,note,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (vid, doc_id, ver_key, row.get("ext") or "", row.get("mime") or "",
         row.get("size") or 0, row.get("sha256") or "",
         row.get("page_count") or 0, row.get("char_count") or 0,
         row.get("title") or "", note[:200], db.now()))

    # 只留最近 N 个版本，更早的连对象存储一起删
    old = db.q("SELECT id, stored FROM doc_versions WHERE doc_id=? "
               "ORDER BY created_at DESC OFFSET ?", (doc_id, VERSION_KEEP))
    for o in old:
        try:
            store.delete(o["stored"])
        except Exception:
            pass
        db.ex("DELETE FROM doc_versions WHERE id=?", (o["id"],))
    return vid


def list_versions(doc_id: str) -> list[dict]:
    rows = db.q("SELECT * FROM doc_versions WHERE doc_id=? ORDER BY created_at DESC",
                (doc_id,))
    out_items = []
    for i, r in enumerate(rows):
        d = dict(r)
        # 最新那份标出来（就是当前内容，不是历史）
        d["current"] = (i == 0 and False)
        out_items.append(d)
    return out_items


def restore_version(doc_id: str, vid: str) -> bool:
    """回滚到某个历史版本。

    回滚前先把当前内容归档 —— 否则「回滚」本身变成不可逆操作，
    试错了就找不回来。
    """
    ver = db.q1("SELECT * FROM doc_versions WHERE id=? AND doc_id=?", (vid, doc_id))
    if not ver:
        return False
    row = db.doc_by_id(doc_id, include_deleted=True)
    if not row:
        return False

    archive_current(doc_id, note="回滚前自动备份")

    # 把版本文件复制回正式位置。沿用原 doc_id 的 stored 命名，
    # 这样阅读器/下载/预览全都不用改。
    new_stored = f"{doc_id}.{ver.get('ext') or 'bin'}"
    try:
        store.copy(ver["stored"], object_key(new_stored))
    except Exception:
        try:
            tmp = tempfile.mkstemp(dir=FILES_DIR, suffix=".res")[1]
            store.download_to(ver["stored"], tmp)
            store.put_file(tmp, object_key(new_stored),
                           ver.get("mime") or "application/octet-stream")
            os.unlink(tmp)
        except Exception:
            return False

    # 本地缓存要换掉，否则还会读到旧内容
    for p in (os.path.join(FILES_DIR, row.get("stored") or ""),
              os.path.join(FILES_DIR, new_stored),
              os.path.join(PREVIEW_DIR, f"{doc_id}.pdf")):
        try:
            if os.path.exists(p):
                os.unlink(p)
        except OSError:
            pass

    db.ex(
        "UPDATE docs SET stored=?, ext=?, mime=?, size=?, sha256=?, status='pending', "
        "error='', updated_at=? WHERE id=?",
        (new_stored, ver.get("ext") or "", ver.get("mime") or "",
         ver.get("size") or 0, ver.get("sha256") or "", db.now(), doc_id))
    submit_parse(doc_id)
    return True


def save_local_path(path: str, extra: dict | None = None) -> dict:
    with open(path, "rb") as f:
        return save_upload(os.path.basename(path), f, extra)


# 回收站保留天数的默认值（环境变量可覆盖）。
# 运行时真正生效的是 trash_keep_days()：管理员在系统管理页能改，
# 改完存在 app_settings 里，下一个清理周期就生效，不用改 .env 重启。
TRASH_KEEP_DAYS = int(os.environ.get("TRASH_KEEP_DAYS", "30"))


def trash_keep_days() -> int:
    """当前生效的回收站保留天数：设置页 > 环境变量 > 默认 30 天。"""
    try:
        from . import settings
        n = settings.get_int("trash_keep_days", TRASH_KEEP_DAYS)
    except Exception:
        n = TRASH_KEEP_DAYS
    return max(1, min(int(n or TRASH_KEEP_DAYS), 365))


def delete_doc(doc_id: str) -> bool:
    """删除 = 移入回收站（软删）。

    为什么改成软删：原来直接 DELETE FROM docs + 删对象存储文件，
    误删就永久消失，只能整库恢复备份 —— 为了找回一份文档丢掉别人
    在这之后的全部操作，不划算。主流文档系统都有回收站。

    软删只打一个时间戳，原件、页面文本、进度、分享全部保留；
    恢复就是清掉时间戳，一切照旧。30 天后由 purge_expired() 真删。
    """
    row = db.doc_by_id(doc_id)
    if not row:
        return False
    db.ex("UPDATE docs SET deleted_at=?, updated_at=? WHERE id=?",
          (db.now(), db.now(), doc_id))
    # 分享链接必须立刻失效：文档都进回收站了，外链还能下载就说不通
    db.ex("UPDATE shares SET revoked=1 WHERE doc_id=? AND COALESCE(revoked,0)=0", (doc_id,))
    return True


def restore_doc(doc_id: str) -> bool:
    """从回收站恢复。"""
    row = db.doc_by_id(doc_id, include_deleted=True)
    if not row:
        return False
    if not (row.get("deleted_at") or ""):
        return True                       # 本来就没删，幂等
    db.ex("UPDATE docs SET deleted_at='', updated_at=? WHERE id=?", (db.now(), doc_id))
    # 恢复时把当初因删除而吊销的分享一并解禁？
    # 不 —— 吊销是用户明确的动作（哪怕是被删除连带触发），
    # 悄悄恢复等于绕过他的意图。让他手动重建。
    return True


def purge_doc(doc_id: str) -> bool:
    """彻底删除（不可恢复）：删对象存储原件、缓存、页面文本、分享。

    只有回收站里的文档才允许彻底删 —— 否则误调一次就把活文档抹了。
    """
    row = db.doc_by_id(doc_id, include_deleted=True)
    if not row:
        return False
    if not (row.get("deleted_at") or ""):
        return False                      # 必须先进回收站

    stored = row.get("stored") or ""
    if stored:
        try:
            store.delete(object_key(stored))
        except Exception:
            pass                          # 对象存储删失败不该阻断数据库清理
        for p in (os.path.join(FILES_DIR, stored), os.path.join(FILES_DIR, stored + ".part")):
            try:
                if os.path.exists(p):
                    os.unlink(p)
            except OSError:
                pass
    try:
        store.delete(thumb_key(doc_id))
    except Exception:
        pass
    for p in (os.path.join(THUMB_DIR, f"{doc_id}.jpg"),
              os.path.join(PREVIEW_DIR, f"{doc_id}.pdf")):
        try:
            if os.path.exists(p):
                os.unlink(p)
        except OSError:
            pass
    for t in ("pages", "chunks", "progress", "collection_docs", "jobs", "shares"):
        db.ex(f"DELETE FROM {t} WHERE doc_id=?", (doc_id,))
    db.ex("DELETE FROM docs WHERE id=?", (doc_id,))
    return True


def trash_list(limit: int = 100, offset: int = 0, owner_id: str = "") -> dict:
    """回收站列表。owner_id 为空 = 看全部（管理员）。"""
    # 条件直接带 t. 前缀：之前用字符串替换加前缀，
    # 一旦条件里出现 " AND " 之外的写法就会拼错，不如一开始就写清楚
    where = ["COALESCE(t.deleted_at,'')<>''"]
    args: list = []
    if owner_id:
        where.append("t.owner_id=?")
        args.append(owner_id)
    cond = " WHERE " + " AND ".join(where)

    total = db.q1(f"SELECT COUNT(*) c FROM docs t{cond}", args) or {"c": 0}
    rows = db.q(
        "SELECT t.*, u.username AS owner_name, u.nickname AS owner_nick "
        f"FROM docs t LEFT JOIN users u ON u.id=t.owner_id{cond} "
        "ORDER BY t.deleted_at DESC LIMIT ? OFFSET ?", args + [limit, offset])

    now = time.time()
    keep = trash_keep_days()
    items = []
    for r in rows:
        d = db.row_to_doc(dict(r))
        d["owner_name"] = r.get("owner_nick") or r.get("owner_name") or ""
        # 还剩几天自动清理：让人知道「不恢复就没了」
        left = keep
        ts = (r.get("deleted_at") or "").strip()
        if ts:
            try:
                from datetime import datetime
                t0 = datetime.fromisoformat(ts.replace("Z", "")).timestamp()
                left = max(0, keep - int((now - t0) / 86400))
            except Exception:
                left = keep
        d["days_left"] = left
        items.append(d)

    return {"items": items, "total": int(total["c"]), "keep_days": keep}


def purge_expired() -> int:
    """清理超过保留期的回收站文档。供定时任务调用。

    返回彻底删除的份数。任何人手误删的东西都有 30 天可反悔，
    超过就真删 —— 否则回收站会变成第二份存储，越滚越大。
    """
    try:
        from datetime import datetime, timedelta
        cutoff = (datetime.now() - timedelta(days=trash_keep_days())).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return 0
    rows = db.q("SELECT id FROM docs WHERE COALESCE(deleted_at,'')<>'' AND deleted_at<?",
                (cutoff,))
    n = 0
    for r in rows:
        if purge_doc(r["id"]):
            n += 1
    return n


def reindex_all() -> int:
    rows = db.q(f"SELECT id FROM docs WHERE {db.ALIVE}")
    for r in rows:
        db.set_status(r["id"], "pending")
        submit_parse(r["id"])
    return len(rows)