"""缓存目录清理：防止 preview/files/thumbs 无限增长。

为什么要单独写：`cache/` 现在是 307MB（files）+ 41MB（preview）+ 23MB（thumbs）。
每上传一份 Office 文档，preview 里就多一份 PDF 转换产物，永不删除。
409 份文档已经 300MB+，涨到几千份会直接占满磁盘。

清理策略分开对待：
- preview/  转换产物，可以随时重建 → 按最后访问时间清最老的
- thumbs/   缩略图，很小且重建贵 → 只清孤儿（文档已删的）
- files/    原件缓存，删了要从对象存储重新拉 → 只清孤儿，且更保守

孤儿 = 目录里有文件、但 docs 表里没这个 id。这类文件一定没用，先清。
"""
from __future__ import annotations

import os
import time

from . import db

# 保留上限：超过就按时间清最老的
PREVIEW_MAX_BYTES = 2 * 1024 ** 3      # 2GB
PREVIEW_KEEP_DAYS = 30                 # 或 30 天没碰过
THUMB_MAX_BYTES = 512 * 1024 ** 2      # 512MB


def _doc_ids() -> set[str]:
    """所有文档 id —— 包含回收站里的。

    为什么包含已删：回收站的意义就是「30 天内能恢复」，
    恢复要原件还在。把它们的缓存当孤儿清掉，恢复出来就是个空壳。
    真删除后（purge_doc）会连文件一起删，那时才不在这张表里。
    """
    try:
        return {r["id"] for r in db.q("SELECT id FROM docs")}
    except Exception:
        return set()


def _walk(root: str) -> list[tuple[str, int, float]]:
    """返回 [(路径, 字节数, mtime)]。"""
    out: list[tuple[str, int, float]] = []
    if not os.path.isdir(root):
        return out
    for name in os.listdir(root):
        p = os.path.join(root, name)
        try:
            st = os.stat(p)
        except OSError:
            continue
        if os.path.isfile(p):
            out.append((p, st.st_size, st.st_mtime))
    return out


def _rm(path: str) -> int:
    try:
        n = os.path.getsize(path)
    except OSError:
        n = 0
    try:
        os.unlink(path)
        return n
    except OSError:
        return 0


def clean_orphans(dirs: dict[str, str], alive: set[str]) -> dict:
    """删除「文件名对应的 doc_id 已不在库里」的缓存。

    文件名约定：`{doc_id}.{ext}`、`{doc_id}.jpg`、`{doc_id}.pdf`
    """
    removed, freed = 0, 0
    for label, root in dirs.items():
        for path, size, _mt in _walk(root):
            base = os.path.basename(path)
            doc_id = base.split(".", 1)[0]
            # 只处理长得像 doc_id 的（32 位十六进制），别误删别的文件
            if len(doc_id) != 32 or not all(c in "0123456789abcdef" for c in doc_id):
                continue
            if doc_id in alive:
                continue
            got = _rm(path)
            if got:
                removed += 1
                freed += got
    return {"removed": removed, "freed": freed}


def trim_by_size(root: str, max_bytes: int, keep_days: int = 0) -> dict:
    """按总大小上限裁剪，先清最老的。"""
    files = _walk(root)
    total = sum(f[1] for f in files)
    if total <= max_bytes and not keep_days:
        return {"removed": 0, "freed": 0, "total": total}

    now = time.time()
    removed, freed = 0, 0
    # 先按天数清
    if keep_days:
        cutoff = now - keep_days * 86400
        for path, size, mt in files:
            if mt < cutoff:
                got = _rm(path)
                if got:
                    removed += 1
                    freed += got
                    total -= got
        files = _walk(root)

    # 还超就按时间从老到新清
    if total > max_bytes:
        for path, size, mt in sorted(files, key=lambda x: x[2]):
            if total <= max_bytes:
                break
            got = _rm(path)
            if got:
                removed += 1
                freed += got
                total -= got

    return {"removed": removed, "freed": freed, "total": total}


def run(cache_dir: str) -> dict:
    """跑一轮清理，返回统计（供定时任务与手动触发共用）。"""
    files_dir = os.path.join(cache_dir, "files")
    preview_dir = os.path.join(cache_dir, "preview")
    thumb_dir = os.path.join(cache_dir, "thumbs")

    alive = _doc_ids()
    report = {"orphans": {}, "preview": {}, "thumbs": {}}

    # 孤儿一定没用，三个目录都清
    report["orphans"] = clean_orphans(
        {"files": files_dir, "preview": preview_dir, "thumbs": thumb_dir}, alive)

    # preview 可以重建，放心按大小/时间裁
    report["preview"] = trim_by_size(preview_dir, PREVIEW_MAX_BYTES, PREVIEW_KEEP_DAYS)
    report["thumbs"] = trim_by_size(thumb_dir, THUMB_MAX_BYTES)

    return report

if __name__ == "__main__":
    # 供 systemd timer / 手工调用：python3 -m app.cachegc
    #
    # 顺带跑回收站的过期清理：两者都是「定期清无用数据」，
    # 合在一个定时任务里少一个单元要维护。顺序上先清回收站 ——
    # 它会删掉一批文件，之后再扫孤儿能一并收走。
    import json
    import sys

    from . import service

    try:
        purged = service.purge_expired()
        if purged:
            print(f"[cachegc] 回收站过期彻底删除 {purged} 份", file=sys.stderr)
    except Exception as e:
        print(f"[cachegc] 回收站清理失败: {type(e).__name__}: {e}", file=sys.stderr)

    base = os.environ.get("VAULT_CACHE", "/home/ubuntu/all-docs-v2/cache")
    rep = run(base)
    freed_mb = rep["orphans"].get("freed", 0) / 1024 / 1024
    prev_mb = rep["preview"].get("freed", 0) / 1024 / 1024
    thumb_mb = rep["thumbs"].get("freed", 0) / 1024 / 1024
    print(json.dumps(rep, ensure_ascii=False))
    print(f"[cachegc] 孤儿 {rep['orphans'].get('removed', 0)} 个 / "
          f"preview {rep['preview'].get('removed', 0)} 个 / "
          f"thumbs {rep['thumbs'].get('removed', 0)} 个，"
          f"共释放 {freed_mb + prev_mb + thumb_mb:.1f} MB", file=sys.stderr)
