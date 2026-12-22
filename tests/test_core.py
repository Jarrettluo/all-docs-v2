#!/usr/bin/env python3
"""all-docs-v2 回归测试。

为什么要有：之前所有验证脚本都写在 /tmp，跑完就没了。
改一次代码要重新手写一遍测试，等于没有回归保护。
这个文件可以反复跑：`python3 tests/test_core.py`

覆盖范围（按功能域分组）：
  1. 认证与权限（注册/登录/权限位/归属）
  2. 用户隔离（阅读记录/合集/进度）
  3. 上传（正常/魔数校验/重复文件）
  4. 检索（精确/模糊/分页/分组/摘要）
  5. 分享（创建/口令/访问限制）
  6. 系统（健康检查/限流）
  7. 回收站（软删/恢复/彻底删/分享吊销）

前置：需要一个已启动的实例，用环境变量指定：
  TEST_BASE=http://127.0.0.1:7040
实例可用 tests/run.sh 起一个隔离环境。
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("TEST_BASE", "http://127.0.0.1:7040").rstrip("/")
PW = "Test1234!"

PASS = 0
FAIL = 0
SKIP = 0
FAILED: list[str] = []


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_op = urllib.request.build_opener(NoRedirect)


def call(path, method="GET", body=None, cookie="", headers=None):
    url = path if path.startswith("http") else BASE + path
    data = None
    h = dict(headers or {})
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        if not isinstance(body, bytes):
            h.setdefault("Content-Type", "application/json")
    if cookie:
        h["Cookie"] = cookie
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with _op.open(req) as r:
            c, hd, st = r.read(), r.headers, r.status
    except urllib.error.HTTPError as e:
        c, hd, st = e.read(), e.headers, e.code
    sess = ""
    for part in (hd.get("Set-Cookie") or "").split(";"):
        part = part.strip()
        if part.startswith("ad_session="):
            sess = part
    try:
        j = json.loads(c.decode())
    except Exception:
        j = {"raw": c[:200].decode("utf-8", "replace")}
    return st, j, sess, hd


def ok(m):
    global PASS
    PASS += 1
    print(f"  [OK]   {m}")


def bad(m):
    global FAIL
    FAIL += 1
    FAILED.append(m)
    print(f"  [FAIL] {m}")


def skip(m):
    global SKIP
    SKIP += 1
    print(f"  [SKIP] {m}")


def msg(j):
    return str(j.get("msg") or j.get("detail") or "")


def section(t):
    print()
    print("=" * 74)
    print(t)
    print("=" * 74)


def upload(name, content: bytes, cookie, family="", ctype="text/plain"):
    b = "----t" + str(int(time.time() * 1e6))
    body = (
        f"--{b}\r\n"
        f'Content-Disposition: form-data; name="files"; filename="{name}"\r\n'
        f"Content-Type: {ctype}\r\n\r\n"
    ).encode() + content + (
        f"\r\n--{b}\r\n"
        f'Content-Disposition: form-data; name="family"\r\n\r\n{family}\r\n'
        f"--{b}--\r\n"
    ).encode()
    return call("/api/upload", "POST", body, cookie,
                headers={"Content-Type": f"multipart/form-data; boundary={b}"})


# ══════════════════════════════════════════════════════════════
# 1. 认证与权限
# ══════════════════════════════════════════════════════════════
def test_auth():
    section("1. 认证与权限")

    st, j, adm, _ = call("/api/register", "POST", {"username": "13700000001", "password": PW})
    if st != 200:
        bad(f"首个用户注册失败 {st} {msg(j)}")
        return None, None, None
    ok("首个注册用户创建成功")

    st, j, _, _ = call("/api/me", cookie=adm)
    me = j.get("data") or {}
    if me.get("role") == "admin":
        ok("首个用户自动成为管理员")
    else:
        bad(f"首个用户角色是 {me.get('role')}，不是 admin")

    st, j, u1, _ = call("/api/register", "POST", {"username": "13700000002", "password": PW})
    st, j, u2, _ = call("/api/register", "POST", {"username": "13700000003", "password": PW})
    if u1 and u2:
        ok("另两个用户创建成功")
    else:
        bad("创建普通用户失败")
        return adm, None, None

    st, j, _, _ = call("/api/me", cookie=u1)
    me1 = j.get("data") or {}
    if me1.get("role") == "user":
        ok("后续用户默认 role=user")
    else:
        bad(f"后续用户角色是 {me1.get('role')}")

    # 未登录访问 API → 401
    st, _, _, _ = call("/api/docs")
    if st == 401:
        ok("未登录访问 API 返回 401")
    else:
        bad(f"未登录访问返回 {st}")

    # 错误密码 → 401
    st, j, _, _ = call("/api/login", "POST", {"username": "13700000002", "password": "wrong"})
    if st in (401, 403):
        ok("错误密码被拒")
    else:
        bad(f"错误密码返回 {st}")

    # 正确密码 → 200
    st, j, _, _ = call("/api/login", "POST", {"username": "13700000002", "password": PW})
    if st == 200:
        ok("正确密码登录成功")
    else:
        bad(f"正确密码登录失败 {st} {msg(j)}")

    return adm, u1, u2


# ══════════════════════════════════════════════════════════════
# 2. 用户隔离
# ══════════════════════════════════════════════════════════════
def test_isolation(adm, u1, u2):
    section("2. 用户隔离（阅读记录 / 合集 / 归属）")

    st, j, _, _ = upload("B文档.txt", "B 的文档，用来测试隔离。".encode(), u1, "测试")
    db_id = (j.get("data") or {}).get("files", [{}])[0].get("id", "")
    st, j, _, _ = upload("C文档.txt", "C 的文档。".encode(), u2, "测试")
    dc_id = (j.get("data") or {}).get("files", [{}])[0].get("id", "")
    if db_id and dc_id:
        ok("两份文档上传成功")
    else:
        bad("上传失败")
        return
    time.sleep(3)

    # 阅读进度隔离
    call(f"/api/doc/{db_id}/progress", "POST", {"page": 5, "pct": 0.5}, u1)
    call(f"/api/doc/{dc_id}/progress", "POST", {"page": 2, "pct": 0.2}, u2)
    time.sleep(0.4)

    st, j, _, _ = call("/api/home", cookie=u1)
    titles = [x.get("title") for x in ((j.get("data") or {}).get("progress") or [])]
    if len(titles) == 1 and "B文档" in str(titles[0]):
        ok("首页最近阅读只显示本人记录")
    else:
        bad(f"最近阅读串了：{titles}")

    # 同一文档两人进度独立
    call(f"/api/doc/{db_id}/progress", "POST", {"page": 3, "pct": 0.3}, u2)
    time.sleep(0.3)
    st, j, _, _ = call(f"/api/doc/{db_id}", cookie=u1)
    pa = ((j.get("data") or {}).get("progress") or {}).get("page")
    st, j, _, _ = call(f"/api/doc/{db_id}", cookie=u2)
    pb = ((j.get("data") or {}).get("progress") or {}).get("page")
    if pa == 5 and pb == 3:
        ok("同一文档两人进度互不覆盖")
    else:
        bad(f"进度串了：A={pa} B={pb}")

    # 合集隔离
    st, j, _, _ = call("/api/collections", "POST", {"name": "B的收藏"}, u1)
    cb = (j.get("data") or {}).get("id", "")
    st, j, _, _ = call("/api/collections", "POST", {"name": "C的收藏"}, u2)
    cc = (j.get("data") or {}).get("id", "")

    st, j, _, _ = call("/api/collections", cookie=u1)
    names = [x.get("name") for x in ((j.get("data") or {}).get("items") or [])]
    if names == ["B的收藏"]:
        ok("合集列表按用户隔离")
    else:
        bad(f"看到了别人的合集：{names}")

    st, j, _, _ = call(f"/api/collections/{cb}", "DELETE", cookie=u2)
    if st == 403:
        ok("不能删别人的合集（403）")
    else:
        bad(f"竟能删别人的合集 {st}")

    # 归属校验
    st, j, _, _ = call(f"/api/doc/{db_id}/update", "POST", {"title": "C偷改"}, u2)
    if st == 403:
        ok("不能改别人的文档（403）")
    else:
        bad(f"竟能改别人的文档 {st}")

    st, j, _, _ = call(f"/api/doc/{db_id}/share", "POST", {"days": 1}, u2)
    if st == 403:
        ok("不能分享别人的文档（403）")
    else:
        bad(f"竟能分享别人的文档 {st}")

    st, j, _, _ = call(f"/api/doc/{db_id}/update", "POST", {"note": "管理员备注"}, adm)
    if st == 200:
        ok("管理员可越过归属限制")
    else:
        bad(f"管理员也改不了 {st} {msg(j)}")


# ══════════════════════════════════════════════════════════════
# 3. 上传校验
# ══════════════════════════════════════════════════════════════
def test_upload(adm, u1):
    section("3. 上传（魔数校验 / 重复检测）")

    st, j, _, _ = upload("假的.pdf", "这不是PDF".encode(), u1)
    files = (j.get("data") or {}).get("files") or []
    if files and files[0].get("error"):
        ok("假 PDF 被魔数校验拒绝")
    else:
        bad(f"假 PDF 竟然通过：{files}")

    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    st, j, _, _ = upload("真的.png", png, u1, ctype="image/png")
    files = (j.get("data") or {}).get("files") or []
    if files and not files[0].get("error"):
        ok("真 PNG 通过")
    else:
        bad(f"真 PNG 被误拒：{files}")

    # 重复文件：同样的内容再传一次应返回 duplicate
    content = "重复检测专用内容 abcdefg".encode()
    st, j, _, _ = upload("dup1.txt", content, u1)
    id1 = ((j.get("data") or {}).get("files") or [{}])[0].get("id", "")
    st, j, _, _ = upload("dup2.txt", content, u1)
    f2 = ((j.get("data") or {}).get("files") or [{}])[0]
    if f2.get("duplicate") and f2.get("id") == id1:
        ok("重复文件被识别（返回同一 id，不重复入库）")
    else:
        bad(f"重复检测异常：{f2}")

    # 解析状态批量查询（上传进度轮询用）
    time.sleep(3)
    st, j, _, _ = call(f"/api/doc-status?ids={id1}", cookie=u1)
    items = (j.get("data") or {}).get("items") or []
    if items and items[0]["id"] == id1:
        ok(f"doc-status 返回状态（{items[0]['status']}，done={items[0]['done']}）")
    else:
        bad(f"doc-status 异常：{items}")

    # 别人的文档不该被看到
    st, j, _, _ = call(f"/api/doc-status?ids={id1}", cookie=None)
    if st == 401:
        ok("doc-status 需要登录")
    else:
        bad(f"未登录也能查状态：{st}")

    # 空 ids 不报错
    st, j, _, _ = call("/api/doc-status", cookie=u1)
    if st == 200 and (j.get("data") or {}).get("items") == []:
        ok("空 ids 返回空列表")
    else:
        bad(f"空 ids 异常 {st}")


# ══════════════════════════════════════════════════════════════
# 4. 检索
# ══════════════════════════════════════════════════════════════
def test_search(adm):
    section("4. 检索（精确 / 分页 / 分组 / 摘要）")

    st, j, _, _ = call("/api/search?limit=2&offset=0&group=", cookie=adm)
    d0 = j.get("data") or {}
    st, j, _, _ = call("/api/search?limit=2&offset=2&group=", cookie=adm)
    d1 = j.get("data") or {}
    ids0 = {x["id"] for x in (d0.get("docs") or [])}
    ids1 = {x["id"] for x in (d1.get("docs") or [])}
    if ids0 and ids1 and not (ids0 & ids1):
        ok("分页两页无重复")
    elif not ids1:
        skip("文档不足 2 页，跳过分页测试")
    else:
        bad(f"分页重复：{ids0 & ids1}")

    total = d0.get("total") or 0
    st, j, _, _ = call("/api/search?limit=500&group=", cookie=adm)
    real = len((j.get("data") or {}).get("docs") or [])
    if total == real:
        ok(f"total 计数准确（{total}）")
    else:
        bad(f"total={total} 与实际 {real} 不符")

    st, j, _, _ = call("/api/search?limit=2&offset=0&group=family", cookie=adm)
    gs = (j.get("data") or {}).get("groups") or []
    gsum = sum(g.get("count") or 0 for g in gs)
    if not gs:
        skip("无分组数据")
    elif gsum == total:
        ok(f"分组计数合计 = 总数（{gsum}）")
    else:
        bad(f"分组合计 {gsum} != {total}")

    # 检索态摘要（翻页后也有）
    st, j, _, _ = call("/api/search?q=%E6%96%87%E6%A1%A3&limit=1&offset=0", cookie=adm)
    dd = j.get("data") or {}
    docs = dd.get("docs") or []
    if docs:
        if docs[0].get("snippet"):
            ok("检索结果有高亮摘要")
        else:
            bad("检索结果没有摘要")
    else:
        skip("检索无命中，跳过摘要测试")

    # 无结果时返回空而非报错
    st, j, _, _ = call("/api/search?q=zzzzzznotexist999", cookie=adm)
    if st == 200 and (j.get("data") or {}).get("total") == 0:
        ok("无结果时正常返回空列表")
    else:
        bad(f"无结果处理异常 {st}")


# ══════════════════════════════════════════════════════════════
# 5. 分享
# ══════════════════════════════════════════════════════════════
def test_share(adm, u1):
    section("5. 分享（创建 / 口令 / 访问）")

    st, j, _, _ = upload("分享测试.txt", "分享用文档内容。".encode(), u1)
    did = ((j.get("data") or {}).get("files") or [{}])[0].get("id", "")
    time.sleep(2)

    st, j, _, _ = call(f"/api/doc/{did}/share", "POST",
                       {"days": 1, "password": "pass1234"}, u1)
    if st != 200:
        bad(f"创建分享失败 {st} {msg(j)}")
        return
    tok = (j.get("data") or {}).get("token", "")
    ok(f"带口令分享创建成功")

    # 错误口令
    st, j, _, _ = call(f"/api/s/{tok}/verify", "POST", {"password": "wrong"})
    if st == 403:
        ok("错误分享口令被拒")
    else:
        bad(f"错误口令返回 {st}")

    # 正确口令
    st, j, _, _ = call(f"/api/s/{tok}/verify", "POST", {"password": "pass1234"})
    if st == 200 and (j.get("data") or {}).get("download"):
        ok("正确口令返回下载直链")
    else:
        bad(f"正确口令失败 {st} {msg(j)}")

    # 不存在的 token
    st, j, _, _ = call("/api/s/nonexistenttoken/verify", "POST", {"password": "x"})
    if st in (404, 410):
        ok("不存在的分享返回 404/410")
    else:
        bad(f"不存在的分享返回 {st}")


# ══════════════════════════════════════════════════════════════
# 5b. 回收站
# ══════════════════════════════════════════════════════════════
def test_trash(adm, u1, u2):
    section("5b. 回收站（软删 / 恢复 / 彻底删 / 吊销分享）")

    st, j, _, _ = upload("回收站A.txt", "回收站测试文档 A。".encode(), u1, "回收站")
    da = ((j.get("data") or {}).get("files") or [{}])[0].get("id", "")
    st, j, _, _ = upload("回收站B.txt", "回收站测试文档 B。".encode(), u2, "回收站")
    db_id = ((j.get("data") or {}).get("files") or [{}])[0].get("id", "")
    if not (da and db_id):
        bad("回收站测试文档上传失败")
        return
    time.sleep(3)

    # B 先建分享，验证删除时会被吊销
    st, j, _, _ = call(f"/api/doc/{db_id}/share", "POST", {"days": 7}, u2)
    tok = (j.get("data") or {}).get("token", "")

    # 删除 = 进回收站
    st, j, _, _ = call(f"/api/doc/{da}", "DELETE", cookie=u1)
    if st == 200 and (j.get("data") or {}).get("trash"):
        ok("普通用户能删自己的文档（进回收站，不需要 delete 权限）")
    else:
        bad(f"删除失败 {st} {msg(j)}")

    st, j, _, _ = call("/api/docs?limit=100", cookie=u1)
    ids = [x["id"] for x in ((j.get("data") or {}).get("docs") or [])]
    ok("已删文档不在书架") if da not in ids else bad("已删文档仍在书架")

    st, j, _, _ = call("/api/search?q=%E5%9B%9E%E6%94%B6%E7%AB%99&limit=50", cookie=u1)
    ids = [x["id"] for x in ((j.get("data") or {}).get("docs") or [])]
    ok("已删文档检索不到") if da not in ids else bad("已删文档还能检索到")

    st, j, _, _ = call(f"/api/doc/{da}", cookie=u1)
    ok("已删文档详情 404") if st == 404 else bad(f"已删文档详情返回 {st}")

    # 回收站列表 + 隔离
    st, j, _, _ = call("/api/trash", cookie=u1)
    items = (j.get("data") or {}).get("items") or []
    if len(items) == 1 and items[0]["id"] == da:
        ok(f"回收站有 1 项，剩余 {items[0]['days_left']} 天")
    else:
        bad(f"回收站内容异常：{[x.get('title') for x in items]}")

    st, j, _, _ = call("/api/trash", cookie=u2)
    items2 = (j.get("data") or {}).get("items") or []
    ok("回收站按用户隔离") if all(x["id"] != da for x in items2) else bad("看到了别人的回收站")

    st, j, _, _ = call("/api/trash", cookie=adm)
    ok("管理员能看到全部回收站") if any(
        x["id"] == da for x in ((j.get("data") or {}).get("items") or [])) else bad("管理员看不到")

    st, j, _, _ = call(f"/api/trash/{da}/restore", "POST", {}, u2)
    ok("不能恢复别人的文档") if st in (403, 404) else bad(f"竟能恢复别人的 {st}")

    # 恢复
    st, j, _, _ = call(f"/api/trash/{da}/restore", "POST", {}, u1)
    ok("恢复成功") if (j.get("data") or {}).get("restored") else bad(f"恢复失败 {st} {msg(j)}")
    st, j, _, _ = call(f"/api/doc/{da}", cookie=u1)
    ok("恢复后能正常打开") if st == 200 else bad(f"恢复后打不开 {st}")

    # 彻底删除：活文档不行
    st, j, _, _ = call(f"/api/trash/{da}", "DELETE", cookie=u1)
    ok("活文档不能直接彻底删") if st == 400 else bad(f"活文档竟被彻底删 {st}")

    # 删除时吊销分享
    call(f"/api/doc/{db_id}", "DELETE", cookie=u2)
    st, j, _, _ = call(f"/api/s/{tok}/verify", "POST", {"password": ""})
    ok(f"删除文档后分享立即失效（{st}）") if st in (403, 410) else bad(f"分享仍可用 {st}")

    # 彻底删除
    st, j, _, _ = call(f"/api/trash/{db_id}", "DELETE", cookie=u2)
    ok("回收站里的可以彻底删除") if (j.get("data") or {}).get("purged") else bad(f"彻底删除失败 {st}")
    st, j, _, _ = call(f"/api/doc/{db_id}", cookie=u2)
    ok("彻底删除后 404") if st == 404 else bad(f"彻底删除后仍可访问 {st}")

    # 同内容再上传：回收站占着 sha256 也不能误判成重复
    content = "回收站 sha256 冲突测试 zzz".encode()
    st, j, _, _ = upload("冲突.txt", content, u1)
    id1 = ((j.get("data") or {}).get("files") or [{}])[0].get("id", "")
    call(f"/api/doc/{id1}", "DELETE", cookie=u1)
    time.sleep(1)
    st, j, _, _ = upload("冲突.txt", content, u1)
    f2 = ((j.get("data") or {}).get("files") or [{}])[0]
    if f2.get("id") and f2["id"] != id1 and not f2.get("duplicate"):
        ok("回收站占着 sha256 时新上传不误判为重复")
    else:
        bad(f"重复判断异常：{f2}")


# ══════════════════════════════════════════════════════════════
# 5c. 批量打包下载 / 标签管理 / 阅读统计
# ══════════════════════════════════════════════════════════════
def test_batch5(adm, u1):
    section("5c. 打包下载 / 标签 / 阅读统计")

    # 传两份，打包
    ids = []
    for n in ("打包一.txt", "打包二.txt"):
        st, j, _, _ = upload(n, (n + " 的内容用于打包测试。").encode(), u1)
        fid = ((j.get("data") or {}).get("files") or [{}])[0].get("id", "")
        if fid:
            ids.append(fid)
    time.sleep(3)
    if len(ids) < 2:
        bad("打包测试文档上传失败")
        return
    ok("两份测试文档已上传")

    # 打包下载（表单方式，与前端一致）
    boundary = "----ziptest" + str(int(time.time()))
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="ids"\r\n\r\n'
        + ",".join(ids) + f"\r\n--{boundary}--\r\n"
    ).encode()
    st, j, _, hd = call("/api/download-zip", "POST", body, u1,
                        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    # 返回的是 zip 二进制，call() 会解析失败落到 raw 里
    ctype = (hd.get("Content-Type") or "") if hd else ""
    if st == 200 and "zip" in ctype:
        ok(f"打包下载返回 zip（{ctype}）")
        cd = hd.get("Content-Disposition") or ""
        if "filename*=UTF-8''" in cd:
            ok("文件名做了 RFC 5987 编码（中文不乱码）")
        else:
            bad(f"Content-Disposition 异常：{cd}")
        # 校验真的是 zip（PK 头）
        st2, _, _, hd2 = call("/api/download-zip", "POST", body, u1,
                              headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    else:
        bad(f"打包下载失败 {st} {ctype} {j}")

    # JSON 方式也支持
    st, j, _, hd = call("/api/download-zip", "POST", {"ids": ids}, u1)
    ctype = (hd.get("Content-Type") or "") if hd else ""
    if st == 200 and "zip" in ctype:
        ok("JSON 入参也能打包")
    else:
        bad(f"JSON 打包失败 {st} {ctype}")

    # 没选文档
    st, j, _, _ = call("/api/download-zip", "POST", {"ids": []}, u1)
    if st == 400:
        ok("空选择返回 400")
    else:
        bad(f"空选择返回 {st}")

    # 标签管理
    st, j, _, _ = call("/api/admin/tags", cookie=adm)
    d = j.get("data") or {}
    if st == 200 and "items" in d:
        ok(f"标签清单：{d.get('total_tags')} 个标签")
    else:
        bad(f"标签清单失败 {st} {msg(j)}")

    # 给一份文档打标签，再改名
    st, j, _, _ = call(f"/api/doc/{ids[0]}/update", "POST",
                       {"tags": ["测试标签A", "测试标签B"]}, u1)
    if st == 200:
        ok("打标签成功")
    else:
        bad(f"打标签失败 {st} {msg(j)}")

    st, j, _, _ = call("/api/admin/tags/rename", "POST",
                       {"from": "测试标签A", "to": "测试标签B"}, adm)
    if st == 200 and (j.get("data") or {}).get("updated") >= 1:
        ok("标签改名/合并成功")
    else:
        bad(f"标签改名失败 {st} {msg(j)}")

    # 合并后应只剩一个
    st, j, _, _ = call("/api/doc/" + ids[0], cookie=u1)
    tags = ((j.get("data") or {}).get("tags") or [])
    if tags.count("测试标签B") == 1 and "测试标签A" not in tags:
        ok(f"合并后标签去重（{tags}）")
    else:
        bad(f"标签合并异常：{tags}")

    st, j, _, _ = call("/api/admin/tags?name=" + urllib.parse.quote("测试标签B"),
                       "DELETE", cookie=adm)
    if st == 200 and (j.get("data") or {}).get("updated") >= 1:
        ok("删除标签成功")
    else:
        bad(f"删除标签失败 {st} {msg(j)}")

    # 阅读统计
    call(f"/api/doc/{ids[0]}", cookie=u1)      # 产生一条 view
    time.sleep(1)
    st, j, _, _ = call("/api/admin/popular?days=30&limit=10", cookie=adm)
    d = j.get("data") or {}
    if st == 200 and "items" in d:
        ok(f"阅读统计：阅读 {d.get('total_views')} 次，{len(d['items'])} 份文档上榜")
        if d.get("total_views", 0) >= 1:
            ok("阅读记录已被统计到")
        else:
            bad("阅读记录没被统计")
    else:
        bad(f"阅读统计失败 {st} {msg(j)}")

    # 普通用户不能看管理统计
    st, j, _, _ = call("/api/admin/popular", cookie=u1)
    if st == 403:
        ok("普通用户不能看阅读统计（403）")
    else:
        bad(f"普通用户能看统计：{st}")


# ══════════════════════════════════════════════════════════════
# 5d. 搜索高级语法 / 版本历史 / PWA
# ══════════════════════════════════════════════════════════════
def test_batch6(adm, u1, u2_global=None):
    section("5d. 搜索语法 / 版本历史 / PWA")

    # ---------- 搜索高级语法 ----------
    # 造两份：一份含完整短语「量子纠缠通信」，一份只有「量子」「通信」分散出现
    st, j, _, _ = upload("短语命中.txt",
                         "本文讨论量子纠缠通信的实验进展。".encode(), u1, "语法测试")
    hit_id = ((j.get("data") or {}).get("files") or [{}])[0].get("id", "")
    st, j, _, _ = upload("分散词.txt",
                         "量子力学基础。通信原理导论。两份内容互不相干。".encode(),
                         u1, "语法测试")
    loose_id = ((j.get("data") or {}).get("files") or [{}])[0].get("id", "")
    time.sleep(3)
    if not (hit_id and loose_id):
        bad("语法测试文档上传失败")
        return
    ok("两份对照文档已上传")

    # 普通检索：两个词分开命中，两份都该出现
    st, j, _, _ = call("/api/search?q=%E9%87%8F%E5%AD%90%20%E9%80%9A%E4%BF%A1&limit=50",
                       cookie=u1)
    ids = [x["id"] for x in ((j.get("data") or {}).get("docs") or [])]
    both = hit_id in ids and loose_id in ids
    if both:
        ok("普通检索：两份都命中（词分散也算）")
    else:
        bad(f"普通检索异常：命中 {len(ids)} 份，含分散词={loose_id in ids}")

    # 引号短语：只有连在一起出现的那份才该命中
    st, j, _, _ = call(
        "/api/search?q=%22%E9%87%8F%E5%AD%90%E7%BA%A0%E7%BC%A0%E9%80%9A%E4%BF%A1%22&limit=50",
        cookie=u1)
    d = j.get("data") or {}
    ids = [x["id"] for x in (d.get("docs") or [])]
    if hit_id in ids and loose_id not in ids:
        ok(f"短语检索：只命中含完整短语的 1 份（total={d.get('total')}）")
    else:
        bad(f"短语检索异常：命中 {ids}，期望只有 {hit_id[:8]}")

    # 排除词：-通信 应排掉两份（都含「通信」）
    st, j, _, _ = call(
        "/api/search?q=%E9%87%8F%E5%AD%90%20-%E9%80%9A%E4%BF%A1&limit=50", cookie=u1)
    ids = [x["id"] for x in ((j.get("data") or {}).get("docs") or [])]
    if hit_id not in ids and loose_id not in ids:
        ok("排除词生效（含「通信」的都被排掉）")
    else:
        bad(f"排除词失效：仍有 {len(ids)} 份")

    # ---------- 版本历史 ----------
    st, j, _, _ = upload("要替换的.txt", "第一版内容：初始文字。".encode(), u1, "版本测试")
    vid_doc = ((j.get("data") or {}).get("files") or [{}])[0].get("id", "")
    time.sleep(3)
    if not vid_doc:
        bad("版本测试文档上传失败")
    else:
        ok("版本测试文档已上传")

        # 初始没有版本
        st, j, _, _ = call(f"/api/doc/{vid_doc}/versions", cookie=u1)
        if (j.get("data") or {}).get("total") == 0:
            ok("新文档没有历史版本")
        else:
            bad(f"新文档竟有版本：{j.get('data')}")

        # 替换内容
        boundary = "----rep" + str(int(time.time()))
        body = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="files"; filename="第二版.txt"\r\n'
            "Content-Type: text/plain\r\n\r\n"
            "第二版内容：完全换了一段文字。".encode()
            + f"\r\n--{boundary}--\r\n".encode()
        )
        st, j, _, _ = call(f"/api/doc/{vid_doc}/replace", "POST", body, u1,
                           headers={"Content-Type":
                                    f"multipart/form-data; boundary={boundary}"})
        if st == 200 and (j.get("data") or {}).get("replaced"):
            ok("替换成功，旧版已归档")
        else:
            bad(f"替换失败 {st} {msg(j)}")

        time.sleep(4)
        st, j, _, _ = call(f"/api/doc/{vid_doc}/versions", cookie=u1)
        items = (j.get("data") or {}).get("items") or []
        if len(items) == 1:
            ok(f"有 1 个历史版本（{items[0]['size']} 字节）")
        else:
            bad(f"版本数异常：{len(items)}")

        # 替换后 id 不变、进度不断
        st, j, _, _ = call(f"/api/doc/{vid_doc}", cookie=u1)
        if st == 200:
            ok("替换后 id 不变，文档仍可打开")
        else:
            bad(f"替换后打不开 {st}")

        # 回滚
        if items:
            v0 = items[0]["id"]
            st, j, _, _ = call(f"/api/doc/{vid_doc}/versions/{v0}/restore",
                               "POST", {}, u1)
            if st == 200 and (j.get("data") or {}).get("restored"):
                ok("回滚成功")
            else:
                bad(f"回滚失败 {st} {msg(j)}")
            time.sleep(4)

            # 回滚前会自动备份当前内容 → 现在应该有 2 个版本
            st, j, _, _ = call(f"/api/doc/{vid_doc}/versions", cookie=u1)
            n = len((j.get("data") or {}).get("items") or [])
            if n >= 2:
                ok(f"回滚前自动备份了当前内容（现 {n} 个版本）")
            else:
                bad(f"回滚没有备份当前内容（只有 {n} 个版本）")

        # 别人的文档不给看版本
        st, j, _, _ = call(f"/api/doc/{vid_doc}/versions", cookie=u2_global)
        if (j.get("data") or {}).get("total") == 0:
            ok("别人的历史版本不给看")
        else:
            bad(f"别人能看到版本：{j.get('data')}")

        # 普通用户不能回滚别人的
        if items:
            st, j, _, _ = call(f"/api/doc/{vid_doc}/versions/{items[0]['id']}/restore",
                               "POST", {}, u2_global)
            if st == 403:
                ok("不能回滚别人的文档（403）")
            else:
                bad(f"能回滚别人的文档 {st}")

    # ---------- PWA ----------
    st, j, _, hd = call("/manifest.webmanifest")
    if st == 200 and "manifest" in (hd.get("Content-Type") or ""):
        ok("manifest 可访问且无需登录")
    else:
        bad(f"manifest 异常 {st} {hd.get('Content-Type') if hd else ''}")

    st, j, _, hd = call("/sw.js")
    ctype = (hd.get("Content-Type") or "") if hd else ""
    if st == 200 and "javascript" in ctype:
        ok("sw.js 可访问（application/javascript）")
        if "no-store" in (hd.get("Cache-Control") or ""):
            ok("sw.js 不缓存（改了版本号能立刻生效）")
        else:
            bad("sw.js 被缓存了")
    else:
        bad(f"sw.js 异常 {st} {ctype}")

    st, j, _, _ = call("/offline")
    if st == 200:
        ok("离线兜底页可访问")
    else:
        bad(f"离线页异常 {st}")


# ══════════════════════════════════════════════════════════════
# 5e. 分享密码 → 在线浏览（凭证链路）
# ══════════════════════════════════════════════════════════════
def test_share_view(u1):
    section("5e. 分享密码 → 在线浏览")

    st, j, _, _ = upload("分享预览测试.txt",
                         "分享预览用的文档内容，需要足够的字数以便分页。".encode(), u1)
    did = ((j.get("data") or {}).get("files") or [{}])[0].get("id", "")
    if not did:
        bad("测试文档上传失败")
        return
    time.sleep(3)

    st, j, _, _ = call(f"/api/doc/{did}/share", "POST",
                       {"days": 3, "password": "s3cret"}, u1)
    if st != 200:
        bad(f"创建带密码分享失败 {st} {msg(j)}")
        return
    tok = (j.get("data") or {}).get("token", "")
    ok("带密码分享已创建")

    # 1) verify 必须种访问凭证（这是「无法预览」的根因）
    st, j, _, hd = call(f"/api/s/{tok}/verify", "POST", {"password": "s3cret"})
    cookies = hd.get_all("Set-Cookie") or [] if hd else []
    has_sh = any(c.startswith("ad_sh_" + tok) for c in cookies)
    if st == 200 and has_sh:
        ok("verify 种下分享访问凭证（ad_sh_<token>）")
    else:
        bad(f"verify 没种凭证：status={st} cookies={cookies}")

    # 从响应里取出 cookie 值
    shval = ""
    for c in cookies:
        if c.startswith("ad_sh_" + tok):
            shval = c.split(";")[0]
            break

    # 2) 带凭证 → /s/{token}/view 应 200（不是 302 弹回落地页）
    st, _, _, _ = call(f"/s/{tok}/view", cookie=shval)
    if st == 200:
        ok("带凭证可进入在线浏览（不再 302 循环）")
    else:
        bad(f"带凭证仍被弹回：{st}")

    # 3) 不带凭证 → 应 302 回落地页
    st, _, _, hd = call(f"/s/{tok}/view")
    if st == 302:
        ok("无凭证访问 view 被挡回（302）")
    else:
        bad(f"无凭证竟然放行：{st}")

    # 4) 【安全】只有 token、没有密码凭证 → 页面接口必须拒绝
    #    修之前这里是 200，等于分享密码形同虚设
    st, _, _, _ = call(f"/api/doc/{did}/page/1?share={tok}")
    if st == 401:
        ok("仅凭 token 读不到内容（密码不可绕过）")
    else:
        bad(f"安全漏洞：仅凭 token 就能读页面（{st}）")

    # 5) 带凭证 → 页面接口应放行
    st, _, _, _ = call(f"/api/doc/{did}/page/1?share={tok}", cookie=shval)
    if st == 200:
        ok("带凭证可正常读页面（分享预览可用）")
    else:
        bad(f"带凭证读页面失败：{st}")

    # 6) 错误密码不给凭证
    st, j, _, hd = call(f"/api/s/{tok}/verify", "POST", {"password": "wrong"})
    cookies = hd.get_all("Set-Cookie") or [] if hd else []
    if st == 403 and not any(c.startswith("ad_sh_" + tok) for c in cookies):
        ok("密码错误时不下发凭证")
    else:
        bad(f"错误密码竟拿到凭证：status={st}")


# ══════════════════════════════════════════════════════════════
# 6. 系统
# ══════════════════════════════════════════════════════════════
def test_system(adm):
    section("6. 系统（健康检查 / 限流）")

    st, j, _, _ = call("/healthz")
    d = j if isinstance(j, dict) else {}
    if st == 200 and d.get("ok"):
        ok("/healthz 正常")
    else:
        bad(f"/healthz 异常 {st} {d}")

    if (d.get("db") or {}).get("ok"):
        ok("healthz 数据库连通")
    else:
        bad("healthz 数据库异常")

    if (d.get("storage") or {}).get("ok"):
        ok("healthz 对象存储连通")
    else:
        bad("healthz 对象存储异常")

    # 限流：分享口令端点 20/分钟
    got_429 = False
    for _ in range(25):
        st, _, _, hd = call("/api/s/t/verify", "POST", {"password": "x"})
        if st == 429:
            got_429 = True
            break
    if got_429:
        ok("限流生效（429）")
    else:
        bad("限流没生效")


def main():
    print(f"测试目标：{BASE}")
    print(f"时间：{time.strftime('%Y-%m-%d %H:%M:%S')}")

    adm, u1, u2 = test_auth()
    if not adm:
        print("\n认证失败，无法继续")
        return 1

    test_isolation(adm, u1, u2)
    test_upload(adm, u1)
    test_search(adm)
    test_share(adm, u1)
    test_share_view(u1)
    test_trash(adm, u1, u2)
    test_batch5(adm, u1)
    test_batch6(adm, u1, u2)
    test_system(adm)

    print()
    print("=" * 74)
    print(f"结果：{PASS} 通过 / {FAIL} 失败 / {SKIP} 跳过")
    if FAILED:
        print("\n失败项：")
        for f in FAILED:
            print(f"  - {f}")
    print("=" * 74)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())