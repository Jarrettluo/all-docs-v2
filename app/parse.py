"""文档解析：PDF / Word / PPT / Excel / 文本 / 图片 OCR -> 页码文本 + 结构化块。"""
from __future__ import annotations

import csv
import io
import json
import os
import zipfile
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
    "html": "text", "htm": "text",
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
    "html": "text/html",
    "htm": "text/html",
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


def _pdf_blocks_from_dict(page, exclude_boxes=None) -> list[dict]:
    """按「行间距 + 字号」几何还原段落与标题。

    为什么不用 block 级别：PyMuPDF 常把列表项和正文塞进同一个 block，
    按 block 输出会把一整页列表压成一大段。这里改成逐行收集，
    再用行间距突变、字号跳变、项目符号来判断段落边界。
    """
    from collections import Counter

    raw = page.get_text("dict")
    rows: list[dict] = []
    for blk in raw.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for line in blk.get("lines", []):
            bbox = line.get("bbox") or (0, 0, 0, 0)
            if exclude_boxes and _in_bbox(bbox, exclude_boxes):
                continue
            parts, size = [], 0.0
            for span in line.get("spans", []):
                t = span.get("text") or ""
                if t.strip():
                    parts.append(t)
                    size = max(size, float(span.get("size") or 0))
            txt = "".join(parts).strip()
            if not txt:
                continue
            rows.append({"text": txt, "size": round(size, 1),
                         "x0": float(bbox[0]), "y0": float(bbox[1]), "y1": float(bbox[3])})
    if not rows:
        return []
    rows.sort(key=lambda r: (round(r["y0"], 1), r["x0"]))

    # 正文字号：按字符数加权的众数
    weight = Counter()
    for r in rows:
        weight[r["size"]] += len(r["text"])
    body = weight.most_common(1)[0][0] if weight else 12.0

    # 常规行高与行距（取中位数，抗异常值）
    heights = sorted(r["y1"] - r["y0"] for r in rows if r["y1"] > r["y0"])
    med_h = heights[len(heights) // 2] if heights else body * 1.2
    gaps = []
    for i in range(1, len(rows)):
        g = rows[i]["y0"] - rows[i - 1]["y1"]
        if -1.0 <= g <= med_h * 2.0:
            gaps.append(g)
    gaps.sort()
    med_gap = gaps[len(gaps) // 2] if gaps else 0.0
    # 段间距阈值：显著大于常规行距
    break_gap = max(med_gap + med_h * 0.55, med_gap * 2.2, med_h * 0.6)

    # 切成段落组
    groups: list[list[dict]] = []
    for i, r in enumerate(rows):
        if i == 0:
            groups.append([r])
            continue
        prev = rows[i - 1]
        size_jump = abs(r["size"] - prev["size"]) >= max(1.2, body * 0.14)
        gap_break = (r["y0"] - prev["y1"]) >= break_gap
        bullet = bool(BULLET_RE.match(r["text"]))
        if size_jump or gap_break or bullet:
            groups.append([r])
        else:
            groups[-1].append(r)

    out: list[dict] = []
    for g in groups:
        texts = [x["text"] for x in g]
        main_size = max(x["size"] for x in g)
        ratio = (main_size / body) if body else 1.0
        merged = clean_text("\n".join(texts))
        flat = re.sub(r"\s+", "", merged)
        if not flat:
            continue

        # 标题：字号明显大于正文且文字短
        if len(flat) <= 46 and ratio >= 1.28:
            lvl = 1 if ratio >= 1.70 else 2 if ratio >= 1.42 else 3
            out.append({"type": f"h{lvl}", "text": flat[:120]})
            continue

        # 编号小标题（1.1 / 一、 / 第N章）
        if SUBHEAD.match(merged) and len(flat) <= 40:
            out.append({"type": "h3", "text": re.sub(r"\s+", " ", merged)[:120]})
            continue

        # 列表：组内每遇到项目符号/序号就另起一项（含换行续行）
        if BULLET_RE.match(texts[0]):
            items: list[str] = []
            cur = ""
            for t in texts:
                if BULLET_RE.match(t):
                    if cur.strip():
                        items.append(cur.strip())
                    cur = BULLET_RE.sub("", t).strip()
                else:
                    cur += t.strip()
            if cur.strip():
                items.append(cur.strip())

            # 同一行里用 " - ✅" / " - ✔" 等分隔的多条，拆开
            split_items: list[str] = []
            for it in items:
                parts = INLINE_BULLET.split(it)
                split_items.extend(x.strip() for x in parts if x.strip())
            for it in split_items:
                out.append({"type": "p", "text": it, "_no_merge": True, "_list": True})
            continue
        if len(g) == 1 and BULLET_RE.match(merged):
            item = BULLET_RE.sub("", merged).strip()
            out.append({"type": "p", "text": item or merged, "_no_merge": True, "_list": True})
            continue

        # 普通段落：组内各行拼接（中文不加空格）
        joined = ""
        for t in texts:
            t = t.strip()
            if not t:
                continue
            if not joined:
                joined = t
            elif re.search(r"[A-Za-z0-9]$", joined) and re.match(r"^[A-Za-z0-9]", t):
                joined += " " + t
            else:
                joined += t
        if joined:
            # 普通段落里也含 " - ✅ xxx" 这类内联条目 → 拆成列表
            if INLINE_BULLET.search(joined):
                parts = [x.strip() for x in INLINE_BULLET.split(joined) if x.strip()]
                for idx, part in enumerate(parts):
                    if idx == 0 and not BULLET_RE.match(part) and len(part) <= 12:
                        out.append({"type": "p", "text": part, "_no_merge": True})
                    else:
                        out.append({"type": "p", "text": part, "_no_merge": True, "_list": True})
            else:
                out.append({"type": "p", "text": joined})

    # 连续的短段落（每段 <= 34 字，连续 >= 3 个）视为条目列表 → 紧凑排版
    i = 0
    while i < len(out):
        if out[i].get("type") != "p" or out[i].get("_list"):
            i += 1
            continue
        j = i
        while (j < len(out) and out[j].get("type") == "p"
               and len(re.sub(r"\s+", "", out[j].get("text") or "")) <= 34):
            j += 1
        if j - i >= 3:
            for k in range(i, j):
                out[k]["_list"] = True
                out[k]["_no_merge"] = True
        i = max(j, i + 1)

    return out


def _pdf_tables(page) -> list[tuple[str, dict]]:
    """用 PyMuPDF 的表格识别抓表格，转成 HTML，并返回其包围盒。"""
    out: list[tuple[str, dict]] = []
    try:
        tabs = page.find_tables()
    except Exception:
        return out
    for t in (tabs.tables or []):
        try:
            rows = t.extract()
        except Exception:
            continue
        rows = [[(c or "").replace("\n", " ").strip() for c in r] for r in rows if r]
        if len(rows) < 2 or len(rows[0]) < 2:
            continue
        head, body = rows[0], rows[1:]
        html = ["<table><thead><tr>"]
        html += [f"<th>{_esc_html(c)}</th>" for c in head]
        html.append("</tr></thead><tbody>")
        for r in body:
            html.append("<tr>" + "".join(f"<td>{_esc_html(c)}</td>" for c in r) + "</tr>")
        html.append("</tbody></table>")
        bb = getattr(t, "bbox", None)
        box = {"x0": 0, "y0": 0, "x1": 0, "y1": 0}
        if bb is not None:
            try:
                box = {"x0": float(bb.x0), "y0": float(bb.y0),
                       "x1": float(bb.x1), "y1": float(bb.y1)}
            except Exception:
                try:
                    box = {"x0": float(bb[0]), "y0": float(bb[1]),
                           "x1": float(bb[2]), "y1": float(bb[3])}
                except Exception:
                    pass
        out.append(("".join(html), box))
    return out


def _esc_html(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _in_bbox(line_bbox, boxes) -> bool:
    """判断一行文字是否落在某个表格区域内。"""
    if not boxes:
        return False
    ly = (line_bbox[1] + line_bbox[3]) / 2
    lx = (line_bbox[0] + line_bbox[2]) / 2
    for b in boxes:
        if b["x0"] - 2 <= lx <= b["x1"] + 2 and b["y0"] - 2 <= ly <= b["y1"] + 2:
            return True
    return False


INLINE_BULLET = re.compile(r"\s+-\s+(?=[✅✔☑❌⚠🔥⚡💡📌🎯🚀])")
BULLET_RE = re.compile(r"^\s*(?:[-•·*✅✔►▸→●○▪]|\(?\d{1,2}[.)、）]|[（(]\d{1,2}[）)]|[a-zA-Z][.)])\s*")
SUBHEAD = re.compile(
    r"^(?:\d+(?:\.\d+)+|[一二三四五六七八九十]+[、.]|第[一二三四五六七八九十百零\d]+[章节讲篇部]"
    r"|[（(][一二三四五六七八九十\d]+[）)])\s*\S")
SENT_END = re.compile(r"[。！？；：!?;:.…）)】》”\"\']$")
LIST_MARK_ONLY = re.compile(r"^([-•·*]|\d+[.)、]|[（(]\d+[）)]|\(?[a-zA-Z][.)])$")


def _merge_paragraphs(blocks: list[dict]) -> list[dict]:
    """合并被 PDF 拆碎的段落。

    规则：
      1. 前一段不以句末标点结尾 → 与下一段拼接
      2. 孤立的列表序号（"1." "2."）丢弃或与后续合并
      3. 页码锚点（h4）不参与合并，但会打断合并链
      4. 标题不参与合并
    """
    out: list[dict] = []
    buf = ""
    buf_meta: dict = {}

    def flush():
        nonlocal buf, buf_meta
        if buf.strip():
            item = {"type": "p", "text": buf.strip()}
            item.update(buf_meta)
            out.append(item)
        buf = ""
        buf_meta = {}

    for b in blocks:
        t = b.get("type")
        txt = (b.get("text") or "").strip()

        if t != "p":
            flush()
            out.append(b)
            continue

        if not txt:
            continue

        # 孤立的列表符号：丢弃（真正内容在后续块）
        if LIST_MARK_ONLY.match(txt):
            flush()
            continue

        # 带标记的块（列表项 / 小标题）：原样保留，不参与合并
        if b.get("_no_merge") or b.get("_list"):
            flush()
            item = {"type": "p", "text": txt}
            for k in ("_list", "_no_merge"):
                if b.get(k):
                    item[k] = True
            out.append(item)
            continue

        if not buf:
            buf = txt
            continue

        if not buf:
            buf = txt
            continue

        # 前一段已完整收尾 → 另起一段
        if SENT_END.search(buf):
            flush()
            buf = txt
            continue

        # 否则拼接（中文不加空格；西文之间补空格）
        if re.search(r"[A-Za-z0-9]$", buf) and re.match(r"^[A-Za-z0-9]", txt):
            buf += " " + txt
        else:
            buf += txt

        # 拼得过长时收一段，避免出现巨型段落
        if len(buf) > 800:
            flush()

    flush()
    return out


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
        used_ocr = False
        if len(text) < 40 and ocr_used < ocr_limit:
            pix = page.get_pixmap(dpi=200, colorspace=fitz.csGRAY)
            ocr_text = clean_text(_ocr_image(pix.tobytes("png")))
            if len(ocr_text) > len(text):
                text = ocr_text
                ocr_used += 1
                used_ocr = True
        pages.append((i + 1, text))

        # 页码锚点（供检索跳转定位）
        blocks.append({"type": "h4", "text": f"第 {i + 1} 页", "_page": i + 1})

        if used_ocr or not text:
            for para in (text or "").split("\n"):
                para = para.strip()
                if para:
                    blocks.append({"type": "p", "text": para})
            continue

        tables = _pdf_tables(page)
        boxes = [t[1] for t in tables]
        page_blocks = _pdf_blocks_from_dict(page, exclude_boxes=boxes)
        if page_blocks or tables:
            blocks.extend(page_blocks)
            for html, _b in tables:
                blocks.append({"type": "table", "html": html})
        else:
            for para in text.split("\n"):
                para = para.strip()
                if para:
                    blocks.append({"type": "p", "text": para})

    doc.close()
    blocks = _merge_paragraphs(blocks)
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

MD_BULLET = re.compile(r"^\s*[-*+]\s+(.*)")
MD_ORDERED = re.compile(r"^\s*\d+[.)]\s+(.*)")
MD_QUOTE = re.compile(r"^\s*>\s?(.*)")
MD_HR = re.compile(r"^\s*([-*_])\s*(?:\1\s*){2,}$")


def parse_text(path: str) -> dict:
    """Markdown / 纯文本解析：保留块级结构（标题、引用、列表、代码块、分隔线）。"""
    raw = open(path, "rb").read(20 * 1024 * 1024)
    text = ""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except Exception:
            continue
    text = CTRL.sub("", text or "").replace("\r\n", "\n").replace("\r", "\n")

    blocks: list[dict] = []
    lines = text.split("\n")
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        s = line.strip()

        # 空行
        if not s:
            i += 1
            continue

        # 代码块 ``` / ~~~
        fence = re.match(r"^\s*(```+|~~~+)\s*([\w+#-]*)\s*$", line)
        if fence:
            marker = fence.group(1)[0] * 3
            lang = fence.group(2) or ""
            i += 1
            buf: list[str] = []
            while i < n and not re.match(r"^\s*" + re.escape(marker[0]) + r"{3,}\s*$", lines[i]):
                buf.append(lines[i])
                i += 1
            i += 1
            code = "\n".join(buf).rstrip()
            if code:
                blocks.append({"type": "code", "text": code, "lang": lang})
            continue

        # 分隔线
        if MD_HR.match(s):
            blocks.append({"type": "hr"})
            i += 1
            continue

        # 标题
        m = re.match(r"^(#{1,6})\s+(.*)", s)
        if m:
            lvl = min(len(m.group(1)), 4)
            blocks.append({"type": f"h{lvl}", "text": clean_text(m.group(2))})
            i += 1
            continue

        # 引用：连续的 > 行合并为一个 blockquote（支持多段）
        if MD_QUOTE.match(line):
            buf: list[str] = []
            while i < n and MD_QUOTE.match(lines[i]):
                buf.append(MD_QUOTE.match(lines[i]).group(1).strip())
                i += 1
            body = clean_text("\n".join(buf)).strip()
            if body:
                blocks.append({"type": "quote", "text": body})
            continue

        # 无序列表：收集连续项，合成一个 list 块
        if MD_BULLET.match(line):
            items: list[str] = []
            while i < n and MD_BULLET.match(lines[i]):
                items.append(clean_text(MD_BULLET.match(lines[i]).group(1)).strip())
                i += 1
            items = [x for x in items if x]
            if items:
                blocks.append({"type": "list", "items": items, "ordered": False})
            continue

        # 有序列表
        if MD_ORDERED.match(line):
            items = []
            while i < n and MD_ORDERED.match(lines[i]):
                items.append(clean_text(MD_ORDERED.match(lines[i]).group(1)).strip())
                i += 1
            items = [x for x in items if x]
            if items:
                blocks.append({"type": "list", "items": items, "ordered": True})
            continue

        # 表格：连续的 | 行
        if s.startswith("|") and s.count("|") >= 2:
            rows: list[list[str]] = []
            has_head = False
            while i < n and lines[i].strip().startswith("|"):
                cur = lines[i].strip()
                if re.fullmatch(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?", cur):
                    has_head = len(rows) == 1
                    i += 1
                    continue
                cells = [c.strip() for c in cur.strip("|").split("|")]
                rows.append([clean_text(c) for c in cells])
                i += 1
            if len(rows) >= 2:
                html = ["<table>"]
                head, body_rows = (rows[0], rows[1:]) if has_head else (None, rows)
                if head:
                    html.append("<thead><tr>" + "".join(
                        f"<th>{_esc_html(c)}</th>" for c in head) + "</tr></thead>")
                html.append("<tbody>")
                for r in body_rows:
                    html.append("<tr>" + "".join(f"<td>{_esc_html(c)}</td>" for c in r) + "</tr>")
                html.append("</tbody></table>")
                blocks.append({"type": "table", "html": "".join(html)})
            continue

        # 编号小标题（1.1 xxx，且很短）
        if re.match(r"^(\d+(\.\d+)*)[、.\s]", s) and len(s) < 60:
            blocks.append({"type": "h3", "text": clean_text(s)})
            i += 1
            continue

        # 普通段落：连续的正文行合并为一段（中文不插空格）
        buf = []
        while i < n:
            cur = lines[i]
            cs = cur.strip()
            if not cs:
                break
            if (re.match(r"^\s*#{1,6}\s", cur) or MD_QUOTE.match(cur) or MD_BULLET.match(cur)
                    or MD_ORDERED.match(cur) or MD_HR.match(cs) or cs.startswith("|")
                    or re.match(r"^\s*(```+|~~~+)", cur)):
                break
            buf.append(cs)
            i += 1
        body = clean_text("\n".join(buf)).strip()
        if body:
            blocks.append({"type": "p", "text": re.sub(r"\n", "", body)})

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

# ---------------- PPTX / Office → PDF（原始版面预览）----------------
# 文本抽取对 PPT 意义不大（一页几句话、排版全丢），真正的价值是「看到原样」。
# 用 LibreOffice 无头模式转 PDF，之后复用 PDF 的逐页渲染与文本层：
#   · 版面 100% 保真（图形、配色、图片、SmartArt 都在）
#   · 顺带得到高质量缩略图（比 pptx 自己取第一张图靠谱）
#   · 转换结果落缓存，只做一次

SOFFICE = os.environ.get("SOFFICE_BIN", "soffice")


OFFICE_ZIP_EXTS = {"pptx", "docx", "xlsx", "pptm", "docm", "xlsm"}


def repair_office_zip(src_path: str, work_dir: str) -> str:
    """修复 OOXML 包里用反斜杠当路径分隔符的条目。

    有些 Windows 打包工具（以及部分导出脚本）会把 zip 条目名写成
    "ppt\\slideMasters/" 这种反斜杠形式。OOXML 规范要求正斜杠，
    LibreOffice 遇到这种条目会直接报 "source file could not be loaded"，
    整份文档打不开（实测某 pptx 58 个条目里有 12 个是坏的）。

    做法：读原包、把条目名归一化成正斜杠、重写一份新包。
    条目内容和顺序保持不变，只在确实存在反斜杠时才动手。
    """
    ext = os.path.splitext(src_path)[1].lower().lstrip(".")
    if ext not in OFFICE_ZIP_EXTS:
        return src_path
    try:
        with zipfile.ZipFile(src_path) as zin:
            entries = zin.infolist()
            if not any("\\" in it.filename for it in entries):
                return src_path          # 正常文件，原样返回
            os.makedirs(work_dir, exist_ok=True)
            dst = os.path.join(work_dir, os.path.basename(src_path))
            seen = set()
            with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
                for it in entries:
                    name = it.filename.replace("\\", "/")
                    if name in seen:
                        continue             # 归一化后重名的丢掉
                    seen.add(name)
                    zi = zipfile.ZipInfo(name, date_time=it.date_time)
                    zi.compress_type = zipfile.ZIP_DEFLATED
                    zi.external_attr = it.external_attr
                    zout.writestr(zi, zin.read(it.filename))
            print("[repair_office_zip] %s -> 归一化 %d 个条目"
                  % (os.path.basename(src_path), len(seen)), flush=True)
            return dst
    except Exception as e:
        print("[repair_office_zip] 跳过（%s）" % e, flush=True)
        return src_path


def office_to_pdf(src_path: str, out_dir: str, timeout: int = 240) -> str | None:
    """把 Office 文档转成 PDF，返回 PDF 路径；失败返回 None。

    用独立 user profile 目录，避免和别的 LibreOffice 实例抢锁
    （并发转换时这是最常见的失败原因）。
    """
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(src_path))[0]
    dst = os.path.join(out_dir, base + ".pdf")
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        return dst

    profile = os.path.join(out_dir, ".lo-profile")
    os.makedirs(profile, exist_ok=True)
    # 部分 OOXML 包条目名用了反斜杠，LibreOffice 会拒绝加载；先修一份
    use_src = repair_office_zip(src_path, os.path.join(out_dir, "_repaired"))
    cmd = [
        SOFFICE, "--headless", "--norestore", "--invisible", "--nolockcheck",
        "-env:UserInstallation=file://" + profile,
        "--convert-to", "pdf",
        "--outdir", out_dir,
        use_src,
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        if r.returncode != 0:
            print("[office_to_pdf] rc=%s stderr=%s" % (
                r.returncode, (r.stderr or b"")[:400]), flush=True)
    except Exception as e:
        print("[office_to_pdf] failed: %s" % e, flush=True)
        return None

    # LibreOffice 用源文件名命名，可能和预期大小写不同，兜底找一下
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        return dst
    for f in os.listdir(out_dir):
        if f.lower().endswith(".pdf") and os.path.getsize(os.path.join(out_dir, f)) > 0:
            got = os.path.join(out_dir, f)
            try:
                os.replace(got, dst)
            except OSError:
                return got
            return dst
    return None
