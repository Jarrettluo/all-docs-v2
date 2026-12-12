#!/usr/bin/env python3
"""批量导入工具：把一整个目录（可递归）的课件/标准/专利灌进文档库。

用法：
  python3 import.py /path/to/docs                      # 递归导入整个目录
  python3 import.py /path/to/docs --family 数据湖仓    # 指定专题（覆盖自动归组）
  python3 import.py /path/to/docs --batch "2026内训"    # 指定批次
  python3 import.py /path/to/docs --tags 课件,内部      # 指定标签
  python3 import.py /path/to/docs --dry-run            # 只列文件，不上传
  python3 import.py /path/to/docs --server http://127.0.0.1:7020

特点：
  - 目录名自动作为「专题」（传入目录的下一级子目录名），保持成套结构
  - 大小写/扩展名不敏感，跳过隐藏文件与临时文件
  - 断点友好：重复文件由服务端 sha256 去重，可重复运行
  - 进度实时输出，失败逐条记录
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
import uuid
from pathlib import Path

ALLOWED = {
    ".pdf", ".doc", ".docx", ".wps", ".rtf",
    ".ppt", ".pptx", ".dps",
    ".xls", ".xlsx", ".csv", ".et",
    ".txt", ".md", ".markdown", ".log",
    ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff",
}
SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "$RECYCLE.BIN"}


def collect(root: Path, family_from_dir: bool):
    """返回 [(path, family_hint)]"""
    items = []
    root = root.resolve()
    if root.is_file():
        return [(root, "")]
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        d = Path(dirpath)
        family = ""
        if family_from_dir and d != root:
            # 用相对路径的第一层目录作为专题
            rel = d.relative_to(root)
            family = rel.parts[0] if rel.parts else ""
        for fn in sorted(filenames):
            if fn.startswith(".") or fn.startswith("~$"):
                continue
            if Path(fn).suffix.lower() not in ALLOWED:
                continue
            items.append((d / fn, family))
    return items


def multipart(fields: dict, files: list[tuple[str, Path]]):
    boundary = "----ad" + uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        if v:
            out.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    for name, p in files:
        out.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{p.name}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n".encode()
        )
        out.append(p.read_bytes())
        out.append(b"\r\n")
    out.append(f"--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


def upload_batch(server: str, batch: list[tuple[Path, str]], family: str, tag_str: str,
                 batch_name: str, chunk: int = 6):
    total_ok = total_dup = total_err = 0
    for i in range(0, len(batch), chunk):
        part = batch[i:i + chunk]
        # 按 family 分组，避免跨专题混传
        groups: dict[str, list[Path]] = {}
        for p, fam in part:
            groups.setdefault(family or fam or "", []).append(p)
        for fam, paths in groups.items():
            body, ctype = multipart(
                {"family": fam, "batch": batch_name, "tags": tag_str},
                [("files", p) for p in paths],
            )
            req = urllib.request.Request(server.rstrip("/") + "/api/upload", data=body,
                                         headers={"Content-Type": ctype})
            try:
                with urllib.request.urlopen(req, timeout=600) as r:
                    data = json.loads(r.read().decode())
                for f in data["data"]["files"]:
                    if f.get("duplicate"):
                        total_dup += 1
                        print(f"  = 跳过重复  {f.get('title', '')[:60]}")
                    elif f.get("error"):
                        total_err += 1
                        print(f"  ✗ 失败      {f['error'][:80]}")
                    else:
                        total_ok += 1
                        print(f"  ✓ 已入库    {f['title'][:60]}")
            except Exception as e:
                total_err += len(paths)
                print(f"  ✗ 批次失败: {e}")
        done = min(i + chunk, len(batch))
        print(f"  [{done}/{len(batch)}]")
    return total_ok, total_dup, total_err


def main():
    ap = argparse.ArgumentParser(description="批量导入文档到全文档库")
    ap.add_argument("path", help="文件或目录")
    ap.add_argument("--server", default="http://127.0.0.1:7020", help="服务地址")
    ap.add_argument("--family", default="", help="统一指定专题（留空则用子目录名）")
    ap.add_argument("--batch", default="", help="批次名")
    ap.add_argument("--tags", default="", help="标签，逗号分隔")
    ap.add_argument("--flat", action="store_true", help="不按子目录分专题")
    ap.add_argument("--dry-run", action="store_true", help="只列出待导入文件")
    args = ap.parse_args()

    root = Path(args.path)
    if not root.exists():
        sys.exit(f"路径不存在: {root}")

    items = collect(root, family_from_dir=not args.flat)
    if not items:
        sys.exit("未找到可导入的文件（支持 PDF/Word/PPT/Excel/图片/文本）")

    total_bytes = sum(p.stat().st_size for p, _ in items)
    fams: dict[str, int] = {}
    for _, f in items:
        fams[f or "(自动归组)"] = fams.get(f or "(自动归组)", 0) + 1

    print(f"待导入 {len(items)} 个文件，共 {total_bytes / 1048576:.1f} MB")
    for f, n in fams.items():
        print(f"  专题「{f}」: {n} 个")
    if args.dry_run:
        for p, f in items[:50]:
            print(f"  {p.relative_to(root) if root.is_dir() else p.name}  [{f or 'auto'}]")
        if len(items) > 50:
            print(f"  … 其余 {len(items) - 50} 个")
        return

    t0 = time.time()
    ok, dup, err = upload_batch(args.server, items, args.family, args.tags, args.batch)
    dt = time.time() - t0
    print(f"\n完成：入库 {ok}，重复跳过 {dup}，失败 {err}，耗时 {dt:.1f}s")
    print(f"解析在后台异步进行，稍等片刻即可检索。查看：{args.server}/")


if __name__ == "__main__":
    main()