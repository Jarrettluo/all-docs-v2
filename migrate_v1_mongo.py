#!/usr/bin/env python3
"""把 v1（Spring Boot 版）MongoDB 里的文档迁移到 v2。

v1 的数据结构（读源码确认，不是猜的）
------------------------------------
集合 `fileDatas`，每条一个 FileDocument：

    id            文档主键
    name          文件名（含后缀）
    size          字节数
    uploadDate    上传时间
    md5           MD5
    suffix        后缀
    description   描述
    contentType   MIME
    content       byte[] —— 早期版本直接存这里
    gridfsId      GridFS 文件名 —— 后来改成存 GridFS，这是**文件名**不是 ObjectId
    thumbId       预览图 GridFS 名
    textFileId    文本提取结果 GridFS 名
    docState      WAITE / ON_PROCESS / SUCCESS / FAIL
    errorMsg      失败原因
    reviewing     是否待审核
    userId/userName  上传者

分类（专题）在另外两个集合里：

    category                {id, name, createDate, updateDate}
    cateDocRelationship     {categoryId, fileId}   ← 多对多

所以「专题」不能从 FileDocument 直接读，要过一次关系表。

用法
----
    # 先干跑，看看有多少、会怎么归类
    python3 migrate_v1_mongo.py --mongo "mongodb://host:27017" --db all-docs --dry-run

    # 真跑（需要一个有 upload 权限的账号）
    python3 migrate_v1_mongo.py --mongo "mongodb://host:27017" --db all-docs \\
        --server http://127.0.0.1:7020 --username admin --password '***'

    # 只迁某个专题 / 限制条数 / 断点续跑
    python3 migrate_v1_mongo.py ... --only-category "国家标准"
    python3 migrate_v1_mongo.py ... --limit 20
    python3 migrate_v1_mongo.py ... --state-file /tmp/migrated.txt

断点续跑：每成功一份就把 v1 的 id 记进 state 文件，重跑自动跳过。
v2 自己还有 SHA-256 去重，重复上传也不会产生两份。
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request

try:
    from bson import ObjectId
    from pymongo import MongoClient
    import gridfs
except ImportError:
    sys.exit("缺少依赖：pip install pymongo  （gridfs 随 pymongo 一起装）")


# --------------------------------------------------------------------------
# v2 上传
# --------------------------------------------------------------------------

class V2Client:
    def __init__(self, server: str, username: str = "", password: str = "",
                 key: str = ""):
        self.server = server.rstrip("/")
        self.cookie = ""
        self.key = key
        if username and password:
            self.login(username, password)
        elif not key:
            sys.exit("需要 --username/--password（普通账号即可，需有 upload 权限）或 --api-key")

    def _request(self, path, data=None, headers=None, method="GET", raw=False):
        url = self.server + path
        h = dict(headers or {})
        if self.cookie:
            h["Cookie"] = self.cookie
        if self.key:
            h["Authorization"] = "Bearer " + self.key
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                body = r.read()
                ck = r.headers.get("Set-Cookie") or ""
                status = r.status
        except urllib.error.HTTPError as e:
            body = e.read()
            ck = e.headers.get("Set-Cookie") or ""
            status = e.code
        for part in ck.split(";"):
            part = part.strip()
            if part.startswith("ad_session="):
                self.cookie = part
        if raw:
            return status, body
        try:
            return status, json.loads(body.decode())
        except Exception:
            return status, {"raw": body[:300].decode("utf-8", "replace")}

    def login(self, username, password):
        st, j = self._request(
            "/api/login", json.dumps({"username": username, "password": password}).encode(),
            {"Content-Type": "application/json"}, "POST")
        if st != 200 or j.get("code") != 0:
            sys.exit(f"登录失败（{st}）：{j.get('msg') or j.get('detail') or j}")
        if not j["data"]["user"]["perms"] or "upload" not in j["data"]["user"]["perms"]:
            sys.exit(f"账号 {username} 没有上传权限，无法迁移")

    def upload(self, filename: str, blob: bytes, family: str = "",
               tags: str = "", batch: str = "") -> dict:
        boundary = "----v1mig" + str(int(time.time() * 1000))
        parts = []
        for k, v in (("family", family), ("tags", tags), ("batch", batch)):
            if v:
                parts.append(
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
                    f"{v}\r\n".encode()
                )
        parts.insert(0,
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="{_safe_name(filename)}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n".encode() + blob + b"\r\n")
        body = b"".join(parts) + f"--{boundary}--\r\n".encode()

        path = "/api/agent/upload" if self.key else "/api/upload"
        st, j = self._request(path, body,
                              {"Content-Type": f"multipart/form-data; boundary={boundary}"},
                              "POST")
        if st != 200 or j.get("code") != 0:
            raise RuntimeError(f"HTTP {st}: {j.get('msg') or j.get('detail') or j}")
        files = (j.get("data") or {}).get("files") or []
        if not files:
            raise RuntimeError("上传返回空结果")
        f0 = files[0]
        if f0.get("error"):
            raise RuntimeError(f0["error"])
        return f0


def _human(n: int) -> str:
    """字节数 → 人类可读。小于 1KB 直接显示字节，避免出现「0 KB」。"""
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1024 / 1024:.1f} MB"


def _safe_name(name: str) -> str:
    """multipart 的 filename 里不能有引号与换行，否则头部会被截断。"""
    name = (name or "未命名").replace('"', "_").replace("\r", "").replace("\n", "")
    return name.strip() or "未命名"


# --------------------------------------------------------------------------
# 从 v1 Mongo 读数据
# --------------------------------------------------------------------------

def _oid(v):
    """GridFS 里 objectId 可能是 ObjectId 也可能是字符串。"""
    if isinstance(v, ObjectId):
        return v
    try:
        return ObjectId(str(v))
    except Exception:
        return None


class V1Source:
    def __init__(self, uri: str, dbname: str):
        self.client = MongoClient(uri, serverSelectionTimeoutMS=8000)
        self.db = self.client[dbname]
        self.fs = gridfs.GridFS(self.db)

    def ping(self) -> dict:
        st = self.client.admin.command("ping")
        names = self.db.list_collection_names()
        return {"ping": st, "collections": sorted(names)}

    def categories(self) -> dict[str, str]:
        """{categoryId: name}"""
        out = {}
        for c in self.db["category"].find({}):
            out[str(c.get("_id"))] = (c.get("name") or "").strip()
        return out

    def doc_to_category(self) -> dict[str, str]:
        """{fileId: categoryName}（一份文档可能属于多个分类，取第一个）"""
        cats = self.categories()
        rel = {}
        for r in self.db["cateDocRelationship"].find({}):
            fid = str(r.get("fileId") or "")
            cid = str(r.get("categoryId") or "")
            name = cats.get(cid)
            if fid and name and fid not in rel:
                rel[fid] = name
        return rel

    def docs(self):
        return self.db["fileDatas"].find({})

    def blob_of(self, doc: dict) -> bytes | None:
        """拿文件内容：优先 content（老版本内嵌），其次 GridFS。"""
        content = doc.get("content")
        if isinstance(content, (bytes, bytearray)) and len(content) > 0:
            return bytes(content)
        gid = (doc.get("gridfsId") or "").strip()
        if not gid:
            return None
        # v1 存的是「GridFS 文件名」，不是 ObjectId（源码里按 filename 查）
        f = self.fs.find_one({"filename": gid})
        if f is None:
            oid = _oid(gid)
            if oid is not None:
                try:
                    f = self.fs.get(oid)
                except Exception:
                    f = None
        if f is None:
            return None
        return f.read()


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="v1 MongoDB → v2 文档迁移")
    ap.add_argument("--mongo", required=True, help="mongodb://user:pass@host:27017")
    ap.add_argument("--db", default="all-docs", help="v1 数据库名（默认 all-docs）")
    ap.add_argument("--server", default="http://127.0.0.1:7020", help="v2 地址")
    ap.add_argument("--username", default="", help="v2 用户名")
    ap.add_argument("--password", default="", help="v2 密码（留空则交互输入）")
    ap.add_argument("--api-key", default="", help="改用智能体 key（免用户名密码）")
    ap.add_argument("--family", default="", help="强制指定专题（覆盖 v1 分类）")
    ap.add_argument("--only-category", default="", help="只迁某个分类")
    ap.add_argument("--limit", type=int, default=0, help="最多迁多少份")
    ap.add_argument("--skip-failed", action="store_true", help="跳过 v1 里解析失败的文档")
    ap.add_argument("--dry-run", action="store_true", help="只统计，不写入")
    ap.add_argument("--state-file", default="", help="断点续跑记录（存已迁移的 v1 id）")
    args = ap.parse_args()

    print("=" * 72)
    print("v1 MongoDB → v2 迁移")
    print("=" * 72)

    # ---- 连 Mongo ----
    try:
        src = V1Source(args.mongo, args.db)
        info = src.ping()
    except Exception as e:
        sys.exit(f"连不上 MongoDB：{e}")
    print(f"Mongo 连接正常，库 {args.db}")
    print(f"  集合：{', '.join(info['collections']) or '(空)'}")
    for need in ("fileDatas",):
        if need not in info["collections"]:
            print(f"  ⚠️  没有集合 {need}，可能库名不对（v1 默认 all-docs，测试环境常用 test）")

    cat_of = src.doc_to_category()
    print(f"  分类关系：{len(cat_of)} 份文档有专题")

    # ---- 断点续跑 ----
    done = set()
    if args.state_file and os.path.exists(args.state_file):
        with open(args.state_file, encoding="utf-8") as f:
            done = {ln.strip() for ln in f if ln.strip()}
        print(f"  续跑：已迁移 {len(done)} 份，将跳过")

    # ---- 统计 ----
    total = scanned = to_sync = no_blob = failed_v1 = skipped_cat = 0
    total = src.db["fileDatas"].count_documents({})
    print(f"  fileDatas 共 {total} 份")

    client = None
    if not args.dry_run:
        pw = args.password
        if args.username and not pw:
            pw = getpass.getpass(f"{args.username} 的密码：")
        client = V2Client(args.server, args.username, pw, args.api_key)
        print(f"  已连上 v2：{args.server}")

    ok = dup = err = 0
    state_f = open(args.state_file, "a", encoding="utf-8") if args.state_file else None

    print("-" * 72)
    try:
        for doc in src.docs():
            scanned += 1
            vid = str(doc.get("_id"))
            if vid in done:
                continue

            name = (doc.get("name") or "").strip() or f"{vid}.bin"
            family = args.family or cat_of.get(vid, "")

            if args.only_category and family != args.only_category:
                skipped_cat += 1
                continue

            if args.skip_failed and str(doc.get("docState") or "").upper() in ("FAIL",):
                failed_v1 += 1
                print(f"  跳过（v1 解析失败）{name}")
                continue

            blob = src.blob_of(doc)
            if not blob:
                no_blob += 1
                print(f"  ⚠️  取不到内容：{name}（gridfsId={doc.get('gridfsId')}）")
                continue

            if args.dry_run:
                to_sync += 1
                flag = f"[{family}]" if family else "[未分类]"
                print(f"  会迁 {flag} {name}  {_human(len(blob))}  "
                      f"state={doc.get('docState')}")
                if args.limit and to_sync >= args.limit:
                    break
                continue

            try:
                r = client.upload(name, blob, family=family,
                                  tags="v1迁移")
                if r.get("duplicate"):
                    dup += 1
                    print(f"  = 已存在（去重）{name}")
                else:
                    ok += 1
                    print(f"  ✓ {('[' + family + '] ') if family else ''}{name}")
                if state_f:
                    state_f.write(vid + "\n")
                    state_f.flush()
                if args.limit and (ok + dup) >= args.limit:
                    print(f"  已达 --limit {args.limit}，停止")
                    break
            except Exception as e:
                err += 1
                print(f"  ✗ {name}: {e}")
    finally:
        if state_f:
            state_f.close()

    print("-" * 72)
    if args.dry_run:
        print(f"干跑结果：扫到 {scanned} 份，可迁 {to_sync} 份，"
              f"无内容 {no_blob}，按分类过滤掉 {skipped_cat}")
        print("确认无误后去掉 --dry-run 再跑一次。")
    else:
        print(f"完成：新增 {ok}，已存在 {dup}，失败 {err}，"
              f"无内容 {no_blob}，扫到 {scanned}")
        if no_blob:
            print("  无内容的通常是 v1 里 content 与 GridFS 都缺失的坏记录，"
                  "可到 v1 后台确认。")
    return 0 if err == 0 else 1


if __name__ == "__main__":
    sys.exit(main())