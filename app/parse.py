"""文档解析：PDF / Word / PPT / Excel / 文本 / 图片 OCR -> 页码文本 + 结构化块。"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import subprocess
import tempfile
from typing import Any

import fitz  # PyMuPDF
import jieba

CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
LATIN = re.compile(r"[A-Za-z0-9]+(?:[._\-/][A-Za-z0-9]+)*")
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

KIND_BY_EXT = {
    "pdf": "pdf",
    "doc": "word", "docx": "word", "wps": "word", "rtf": "word",
    "ppt": "ppt", "pptx": "ppt", "dps": "ppt",
    "xls": "excel", "xlsx": "excel", "csv": "excel", "et": "excel",
    "txt": "text", "md": "text", "markdown": "text", "log": "text",
    "png": "image", "jpg": "image", "jpeg": "image", "bmp": "image",
    "gif": "image", "webp": "image", "tif": "image", "tiff": "image",
}

KIND_LABEL = {
    "pdf": "PDF", "word": "Word", "ppt": "幻灯片", "excel": "表格",
    "text": "文本", "image": "图片", "other": "其他",
}

MIME_BY_EXT = {
    "pdf": "application/pdf",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "ppt": "application/vnd.ms-powerpoint",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv",
    "txt": "text/plain",
    "md": "text/markdown",
    "markdown": "text/markdown",
    "log": "text/plain",
    "rtf": "application/rtf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "bmp": "image/bmp",
    "tif": "image/tiff",
    "tiff": "image/tiff",
}


def clean_text(s: str) -> str:
    s = CTRL.sub("", s or "")
    s = s.replace("\u3000", " ").replace("\xa0", " ")
    # 剔除 Markdown 装饰符，只留内容
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"__(.+?)__", r"\1", s)
    s = re.sub(r"`{1,3}([^`]+)`{1,3}", r"\1", s)
    s = re.sub(r"~~(.+?)~~", r"\1", s)
    # 剔除 Markdown 表格分隔行（|---|---|）
    s = "\n".join(l for l in s.split("\n")
                    if not re.fullmatch(r"\s*\|?[\s:|-]{5,}\|?\s*", l))
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def tokenize(text: str) -> str:
    """切词 + 中文二元组，兼顾精确与模糊召回。"""
    if not text:
        return ""
    text = text[:200000]
    out: list[str] = []
    for w in jieba.cut_for_search(text):
        w = w.strip().lower()
        if not w or w in ("\n", " "):
            continue
        if CJK.search(w) or LATIN.fullmatch(w) or len(w) > 1:
            out.append(w)
    # CJK 二元组
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(run) < 2:
            continue
        for i in range(len(run) - 1):
            out.append(run[i:i + 2])
    seen: set[str] = set()
    uniq = []
    for t in out:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return " ".join(uniq)


def split_pages_by_len(blocks: list[dict], target: int = 2200) -> list[tuple[int, str]]:
    pages: list[tuple[int, str]] = []
    buf: list[str] = []
    size = 0
    no = 1
    for b in blocks:
        t = b.get("text") or ""
        buf.append(t)
        size += len(t)
        if size >= target:
            pages.append((no, "\n\n".join(buf)))
            no += 1
            buf, size = [], 0
    if buf:
        pages.append((no, "\n\n".join(buf)))
    return pages


def blocks_to_markdown(blocks: list[dict]) -> str:
    parts = []
    for b in blocks:
        t = b.get("type")
        if t in ("h1", "h2", "h3"):
            parts.append("#" * int(t[1]) + " " + b.get("text", ""))
        elif t == "table":
            parts.append(b.get("html", ""))
        elif t == "img":
            continue
        else:
            parts.append(b.get("text", ""))
    return "\n\n".join(p for p in parts if p)


# ---------------- PDF ----------------

def _ocr_image(png: bytes) -> str:
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            f.write(png)
            p = f.name
        r = subprocess.run(["tesseract", p, "stdout", "-l", "chi_sim+eng", "--psm", "3"],
                           capture_output=True, timeout=120)
        os.unlink(p)
        return r.stdout.decode("utf-8", "ignore")
    except Exception:
        return ""


def parse_pdf(path: str, ocr_limit: int = 30) -> dict:
    doc = fitz.open(path)
    pages: list[tuple[int, str]] = []
    blocks: list[dict] = []
    ocr_used = 0
    meta = {"pdf_pages": doc.page_count}
    author = (doc.metadata or {}).get("author") or ""
    if author:
        meta["author"] = author
    for i, page in enumerate(doc):
        text = clean_text(page.get_text("text"))
        if len(text) < 40 and ocr_used < ocr_limit:
            pix = page.get_pixmap(dpi=200, colorspace=fitz.csGRAY)
            ocr_text = clean_text(_ocr_image(pix.tobytes("png")))
            if len(ocr_text) > len(text):
                text = ocr_text
                ocr_used += 1
        pages.append((i + 1, text))
        blocks.append({"type": "h3", "text": f"第 {i + 1} 页"})
        if text:
            for para in text.split("\n"):
                para = para.strip()
                if para:
                    blocks.append({"type": "p", "text": para})
    doc.close()
    meta["ocr_pages"] = ocr_used
    return {"pages": pages, "blocks": blocks, "meta": meta, "ocr": 1 if ocr_used else 0}


def render_pdf_page(path: str, page: int, width: int = 1400) -> bytes | None:
    try:
        doc = fitz.open(path)
        if page < 1 or page > doc.page_count:
            return None
        p = doc[page - 1]
        zoom = width / max(p.rect.width, 1)
        m = fitz.Matrix(zoom, zoom)
        pix = p.get_pixmap(matrix=m, colorspace=fitz.csRGB, alpha=False)
        data = pix.tobytes("jpeg", jpg_quality=82)
        doc.close()
        return data
    except Exception:
        return None


# ---------------- DOCX ----------------

def _docx_blocks(path: str) -> list[dict]:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    from docx.oxml.ns import qn

    doc = Document(path)
    blocks: list[dict] = []
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            p = Paragraph(child, doc)
            txt = clean_text(p.text)
            if not txt:
                continue
            style = (p.style.name or "").lower()
            if style.startswith("heading") or style.startswith("标题"):
                m = re.search(r"(\d)", style)
                lvl = int(m.group(1)) if m else 2
                blocks.append({"type": f"h{min(max(lvl, 1), 3)}", "text": txt})
            elif style in ("title", "subtitle"):
                blocks.append({"type": "h1", "text": txt})
            else:
                blocks.append({"type": "p", "text": txt})
        elif child.tag == qn("w:tbl"):
            t = Table(child, doc)
            rows = []
            for row in t.rows[:400]:
                cells = []
                for c in row.cells[:24]:
                    cells.append(clean_text(c.text).replace("\n", " "))
                rows.append(cells)
            if not rows:
                continue
            html = ["<table><tbody>"]
            for r in rows:
                html.append("<tr>" + "".join(f"<td>{_esc(x)}</td>" for x in r) + "</tr>")
            html.append("</tbody></table>")
            blocks.append({"type": "table", "html": "".join(html),
                           "text": "\n".join(" | ".join(r) for r in rows)})
    return blocks


def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def parse_docx(path: str) -> dict:
    blocks = _docx_blocks(path)
    pages = split_pages_by_len(blocks)
    meta = {"paragraphs": sum(1 for b in blocks if b["type"] == "p"),
            "tables": sum(1 for b in blocks if b["type"] == "table")}
    return {"pages": pages, "blocks": blocks, "meta": meta, "ocr": 0}


def parse_doc_legacy(path: str) -> dict:
    try:
        r = subprocess.run(["catdoc", "-w", path], capture_output=True, timeout=90)
        text = clean_text(r.stdout.decode("utf-8", "ignore") or r.stdout.decode("gbk", "ignore"))
    except Exception as e:
        text = ""
    if not text.strip():
        raise RuntimeError("旧版 .doc 解析失败（文件可能损坏或加密）")
    paras = [p.strip() for p in text.split("\n") if p.strip()]
    blocks = [{"type": "p", "text": p} for p in paras]
    return {"pages": split_pages_by_len(blocks), "blocks": blocks, "meta": {"legacy": True}, "ocr": 0}


# ---------------- PPTX ----------------

def parse_pptx(path: str) -> dict:
    from pptx import Presentation
    prs = Presentation(path)
    pages: list[tuple[int, str]] = []
    blocks: list[dict] = []
    md_noise = re.compile(r"^\s*(```[a-zA-Z]*|---+|\*\*\*+|___+)\s*$")
    for i, slide in enumerate(prs.slides, 1):
        texts: list[str] = []
        title = ""
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False):
                continue
            t = clean_text(shape.text_frame.text)
            if not t:
                continue
            if not title and getattr(shape, "is_placeholder", False):
                title = t.split("\n")[0][:120]
            texts.append(t)
        if slide.has_notes_slide:
            note = clean_text(slide.notes_slide.notes_text_frame.text)
            if note:
                texts.append("〔备注〕" + note)
        page_text = "\n".join(texts)
        pages.append((i, page_text))
        blocks.append({"type": "h2", "text": f"{i}. {title or '幻灯片'}"})
        for t in texts:
            for para in t.split("\n"):
                para = para.strip()
                if not para or md_noise.match(para):
                    continue
                # 跳过与幻灯片标题重复的正文（PPT 常见：标题占位符 + 同名文本框）
                if title and para == title:
                    continue
                if title and para.startswith(title) and len(para) - len(title) < 3:
                    continue
                blocks.append({"type": "p", "text": para})
    return {"pages": pages, "blocks": blocks,
            "meta": {"slides": len(prs.slides)}, "ocr": 0}


# ---------------- Excel / CSV ----------------

def parse_xlsx(path: str) -> dict:
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    pages: list[tuple[int, str]] = []
    blocks: list[dict] = []
    for i, ws in enumerate(wb.worksheets, 1):
        rows: list[list[str]] = []
        for r_i, row in enumerate(ws.iter_rows(values_only=True)):
            if r_i >= 800:
                break
            vals = [("" if v is None else str(v)) for v in (row or [])[:30]]
            if any(v.strip() for v in vals):
                rows.append(vals)
        text = "\n".join(" | ".join(r) for r in rows)
        pages.append((i, text))
        blocks.append({"type": "h2", "text": f"工作表：{ws.title}"})
        html = ["<table><tbody>"]
        for r in rows[:400]:
            html.append("<tr>" + "".join(f"<td>{_esc(x)}</td>" for x in r) + "</tr>")
        html.append("</tbody></table>")
        blocks.append({"type": "table", "html": "".join(html), "text": text})
    wb.close()
    return {"pages": pages, "blocks": blocks,
            "meta": {"sheets": len(pages)}, "ocr": 0}


def parse_csv(path: str) -> dict:
    raw = open(path, "rb").read(4 * 1024 * 1024)
    for enc in ("utf-8-sig", "gbk", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except Exception:
            continue
    else:
        text = raw.decode("utf-8", "ignore")
    rows = list(csv.reader(io.StringIO(text)))[:800]
    t = "\n".join(" | ".join(r[:30]) for r in rows)
    html = ["<table><tbody>"]
    for r in rows[:400]:
        html.append("<tr>" + "".join(f"<td>{_esc(x)}</td>" for x in r[:30]) + "</tr>")
    html.append("</tbody></table>")
    blocks = [{"type": "table", "html": "".join(html), "text": t}]
    return {"pages": [(1, t)], "blocks": blocks, "meta": {"rows": len(rows)}, "ocr": 0}


# ---------------- TXT / MD ----------------

def parse_text(path: str) -> dict:
    raw = open(path, "rb").read(20 * 1024 * 1024)
    text = ""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except Exception:
            continue
    text = clean_text(text)
    blocks: list[dict] = []
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            continue
        m = re.match(r"^(#{1,3})\s+(.*)", s)
        if m:
            blocks.append({"type": f"h{len(m.group(1))}", "text": m.group(2)})
        elif re.match(r"^(\d+(\.\d+)*)[、.\s]", s) and len(s) < 60:
            blocks.append({"type": "h3", "text": s})
        else:
            blocks.append({"type": "p", "text": s})
    return {"pages": split_pages_by_len(blocks), "blocks": blocks, "meta": {}, "ocr": 0}


# ---------------- 图片 OCR ----------------

def parse_image(path: str) -> dict:
    r = subprocess.run(["tesseract", path, "stdout", "-l", "chi_sim+eng", "--psm", "3"],
                       capture_output=True, timeout=180)
    text = clean_text(r.stdout.decode("utf-8", "ignore"))
    blocks = [{"type": "img", "text": ""}] + [{"type": "p", "text": p} for p in text.split("\n") if p.strip()]
    return {"pages": [(1, text)], "blocks": blocks, "meta": {"ocr": True}, "ocr": 1}


# ---------------- 入口 ----------------

def extract(path: str, ext: str) -> dict:
    ext = (ext or "").lower().lstrip(".")
    if ext == "pdf":
        return parse_pdf(path)
    if ext == "docx":
        return parse_docx(path)
    if ext == "doc":
        return parse_doc_legacy(path)
    if ext in ("pptx",):
        return parse_pptx(path)
    if ext in ("ppt",):
        return parse_pptx(path)
    if ext in ("xlsx", "xls"):
        return parse_xlsx(path)
    if ext == "csv":
        return parse_csv(path)
    if ext in ("txt", "md", "markdown", "log"):
        return parse_text(path)
    if ext in ("png", "jpg", "jpeg", "bmp", "gif", "webp", "tif", "tiff"):
        return parse_image(path)
    # 兜底按文本
    return parse_text(path)


def make_thumb(path: str, ext: str, out_path: str, width: int = 420) -> bool:
    ext = (ext or "").lower()
    try:
        if ext == "pdf":
            doc = fitz.open(path)
            if doc.page_count == 0:
                return False
            p = doc[0]
            zoom = width / max(p.rect.width, 1)
            pix = p.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=fitz.csRGB, alpha=False)
            pix.save(out_path)
            doc.close()
            return True
        if ext in ("png", "jpg", "jpeg", "bmp", "gif", "webp", "tif", "tiff"):
            from PIL import Image
            im = Image.open(path)
            im = im.convert("RGB")
            ratio = width / max(im.width, 1)
            im = im.resize((width, max(int(im.height * ratio), 1)))
            im.save(out_path, "JPEG", quality=80)
            return True
    except Exception:
        return False
    return False