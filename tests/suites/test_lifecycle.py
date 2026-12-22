"""用例集：回收站、版本历史、合集、收藏、打包下载、标签管理、阅读统计。"""
from __future__ import annotations

import time
import zipfile
import io

PW = "Test1234!"


def run(c: "Client", R: "Report", ctx: dict):
    adm = c.as_user("13800000001", PW)
    u = c.as_user("13800000002", PW)
    u2 = c.as_user("13800000004", PW)

    # ══════════════════════════════════════════════════════
    R.section("H. 回收站")

    da = u.upload_id("回收站A.txt", "回收站测试文档 A 的内容。".encode(), family="回收站自测")
    db_ = u2.upload_id("回收站B.txt", "回收站测试文档 B 的内容。".encode(), family="回收站自测")
    time.sleep(4)

    if not (da and db_):
        R.bad("回收站测试文档上传", "上传失败")
        return ctx

    # B 先建分享，验证删除时连带吊销
    r = u2.post(f"/api/doc/{db_}/share", {"days": 7})
    tok_b = (r.data or {}).get("token", "")

    # 先读一下产生阅读记录，再删 —— 这样才能验证「删了之后记录要消失」
    u.post(f"/api/doc/{da}/progress", {"page": 1, "pct": 0.3})
    time.sleep(0.5)

    # 删除 = 进回收站
    r = u.delete(f"/api/doc/{da}")
    R.eq(r.status, 200, "删除文档成功")
    R.check((r.data or {}).get("trash") is True, "删除返回 trash=true")
    R.check((r.data or {}).get("keep_days", 0) > 0, "返回保留天数")

    # 删除后各入口都看不到
    r = u.get("/api/docs?limit=200")
    R.check(da not in [x["id"] for x in ((r.data or {}).get("docs") or [])],
            "已删文档不在列表")
    r = u.get(f"/api/doc/{da}")
    R.eq(r.status, 404, "已删文档详情 404")
    r = u.get("/api/search?q=%E5%9B%9E%E6%94%B6%E7%AB%99&limit=100")
    R.check(da not in [x["id"] for x in ((r.data or {}).get("docs") or [])],
            "已删文档检索不到")
    r = u.get("/api/home")
    R.check(da not in [x.get("id") for x in ((r.data or {}).get("recent") or [])],
            "已删文档不在首页最近入库")

    # 回收站里的文档也不能出现在「最近阅读 / 继续阅读」里 ——
    # 2026-12-22 佳瑞报：删掉一张图片后，首页「最近阅读」还挂着它，
    # 点进去 404。根因是 progress 的 JOIN 只按 user_id 过滤，
    # 没排除 deleted_at。这两处裸 SQL（/api/home 与 /api/progress）都漏了。
    prog_ids = [x.get("doc_id") for x in ((r.data or {}).get("progress") or [])]
    R.check(da not in prog_ids, "已删文档不在首页最近阅读", f"实际 {prog_ids}")

    r = u.get("/api/progress")
    pids = [x.get("doc_id") for x in ((r.data or {}).get("items") or [])]
    R.check(da not in pids, "已删文档不在阅读记录列表", f"实际 {pids}")

    # 回收站列表 + 隔离
    r = u.get("/api/trash")
    items = (r.data or {}).get("items") or []
    R.check(any(x["id"] == da for x in items), "回收站包含已删文档")
    R.check(all(x.get("days_left") is not None for x in items),
            "回收站条目带剩余天数")

    r = u2.get("/api/trash")
    R.check(all(x["id"] != da for x in ((r.data or {}).get("items") or [])),
            "回收站按用户隔离")

    r = adm.get("/api/trash")
    R.check(any(x["id"] == da for x in ((r.data or {}).get("items") or [])),
            "管理员能看到全部回收站")

    # 不能恢复别人的
    r = u2.post(f"/api/trash/{da}/restore")
    R.check(r.status in (403, 404), "不能恢复别人的文档", f"实际 {r.status}")

    # 恢复
    r = u.post(f"/api/trash/{da}/restore")
    R.eq(r.status, 200, "恢复自己的文档")
    r = u.get(f"/api/doc/{da}")
    R.eq(r.status, 200, "恢复后详情可打开")
    R.check((r.data or {}).get("page_count", 0) >= 1, "恢复后解析结果还在")
    r = u.get("/api/trash")
    R.check(all(x["id"] != da for x in ((r.data or {}).get("items") or [])),
            "恢复后不在回收站")

    # 活文档不能直接彻底删
    r = u.delete(f"/api/trash/{da}")
    R.eq(r.status, 400, "活文档不能直接彻底删除")

    # 删除时连带吊销分享
    r = u2.delete(f"/api/doc/{db_}")
    R.eq(r.status, 200, "删除带分享的文档")
    r = u2.get(f"/api/s/{tok_b}/verify", cookie="")
    rr = type(c)(c.base).post(f"/api/s/{tok_b}/verify", {"password": ""})
    R.check(rr.status in (403, 404, 410), "删除文档后分享立即失效",
            f"实际 {rr.status}")

    # 彻底删除
    r = u2.delete(f"/api/trash/{db_}")
    R.eq(r.status, 200, "回收站里的可彻底删除")
    R.check((r.data or {}).get("purged") is True, "返回 purged=true")
    r = u2.get(f"/api/doc/{db_}")
    R.eq(r.status, 404, "彻底删除后 404")

    # sha256 冲突：回收站占着同内容时，重传不应误判为重复
    content = "回收站 sha256 冲突测试内容 zzz 2026".encode()
    i1 = u.upload_id("冲突1.txt", content)
    u.delete(f"/api/doc/{i1}")
    time.sleep(1)
    r = u.upload("冲突2.txt", content)
    f0 = ((r.data or {}).get("files") or [{}])[0]
    R.check(f0.get("id") and f0["id"] != i1 and not f0.get("duplicate"),
            "回收站占着 sha256 时新上传不误判重复",
            f"实际 {f0}")
    if f0.get("id"):
        R.eq(u.get(f"/api/doc/{f0['id']}").status, 200, "新上传的文档可打开")

    # ══════════════════════════════════════════════════════
    R.section("I. 版本历史")

    vd = u.upload_id("版本测试.txt", "第一版内容：初始文字。".encode(), family="版本自测")
    time.sleep(4)
    if vd:
        r = u.get(f"/api/doc/{vd}/versions")
        R.eq((r.data or {}).get("total"), 0, "新文档没有历史版本")

        # 替换内容
        b = "----rep" + str(int(time.time() * 1e6))
        body = (f"--{b}\r\n"
                f'Content-Disposition: form-data; name="files"; filename="第二版.txt"\r\n'
                f"Content-Type: text/plain\r\n\r\n"
                ).encode() + "第二版内容：完全换了一段文字。".encode() + \
               f"\r\n--{b}--\r\n".encode()
        r = u.request("POST", f"/api/doc/{vd}/replace", body=body,
                      headers={"Content-Type":
                               f"multipart/form-data; boundary={b}"})
        R.eq(r.status, 200, "替换文档内容")
        R.check((r.data or {}).get("replaced") is True, "返回 replaced=true")
        R.check(bool((r.data or {}).get("version")), "返回归档的版本 id")

        time.sleep(5)
        r = u.get(f"/api/doc/{vd}/versions")
        items = (r.data or {}).get("items") or []
        R.check(len(items) == 1, "替换后产生 1 个历史版本", f"实际 {len(items)}")
        R.eq(u.get(f"/api/doc/{vd}").status, 200, "替换后 id 不变仍可打开")

        # 全文已是新内容
        r = u.get(f"/api/doc/{vd}/text")
        txt = " ".join((p.get("text") or "") for p in
                       ((r.data or {}).get("pages") or []))
        R.check("第二版" in txt, "全文已更新为新版本内容", f"实际 {txt[:60]!r}")

        # 回滚
        if items:
            vid = items[0]["id"]
            r = u.post(f"/api/doc/{vd}/versions/{vid}/restore")
            R.eq(r.status, 200, "回滚到历史版本")
            time.sleep(5)
            r = u.get(f"/api/doc/{vd}/text")
            txt = " ".join((p.get("text") or "") for p in
                           ((r.data or {}).get("pages") or []))
            R.check("第一版" in txt, "回滚后全文是第一版内容", f"实际 {txt[:60]!r}")

            # 回滚前自动备份 → 版本数增加
            r = u.get(f"/api/doc/{vd}/versions")
            n = len((r.data or {}).get("items") or [])
            R.check(n >= 2, "回滚前自动备份了当前内容", f"实际 {n} 个版本")

            # 别人看不到/不能回滚
            r = u2.get(f"/api/doc/{vd}/versions")
            R.eq((r.data or {}).get("total"), 0, "他人看不到历史版本")
            r = u2.post(f"/api/doc/{vd}/versions/{vid}/restore")
            R.eq(r.status, 403, "他人不能回滚")

        # 不存在的版本
        r = u.post(f"/api/doc/{vd}/versions/nonexistent/restore")
        R.check(r.status in (400, 404), "回滚不存在的版本报错",
                f"实际 {r.status}")

    # ══════════════════════════════════════════════════════
    R.section("J. 合集")

    r = u.post("/api/collections", {"name": "我的测试合集", "note": "备注"})
    R.eq(r.status, 200, "创建合集")
    cid = (r.data or {}).get("id", "")

    r = u2.post("/api/collections", {"name": "别人的合集"})
    cid2 = (r.data or {}).get("id", "")

    r = u.get("/api/collections")
    names = [x.get("name") for x in ((r.data or {}).get("items") or [])]
    R.check("我的测试合集" in names, "合集列表包含自己的")
    R.check("别人的合集" not in names, "合集列表不含别人的")

    if cid and da:
        r = u.post(f"/api/collections/{cid}/docs", {"doc_id": da})
        R.eq(r.status, 200, "往自己的合集加文档")
        r = u2.post(f"/api/collections/{cid}/docs", {"doc_id": da})
        R.eq(r.status, 403, "不能往别人的合集加文档")

        r = u.get("/api/collections")
        mine = [x for x in ((r.data or {}).get("items") or [])
                if x.get("id") == cid]
        R.check(bool(mine) and (mine[0].get("n") or 0) >= 1,
                "合集文档数正确")

        r = u.delete(f"/api/collections/{cid}/docs/{da}")
        R.eq(r.status, 200, "从合集移除文档")

    if cid:
        r = u2.delete(f"/api/collections/{cid}")
        R.eq(r.status, 403, "不能删别人的合集")
        r = u.delete(f"/api/collections/{cid}")
        R.eq(r.status, 200, "删自己的合集")

    # ══════════════════════════════════════════════════════
    R.section("K. 批量操作与打包下载")

    fam_bulk = adm.fam_id("批量自测")
    bid = []
    for i in range(3):
        x = u.upload_id(f"批量测试{i}.txt", f"批量内容 {i} 用于打包验证。".encode(),
                        family_id=fam_bulk)
        if x:
            bid.append(x)
    time.sleep(4)

    if len(bid) >= 3:
        # bulk 改专题：value 现在必须是已存在的专题 id（或已存在的专题名）
        fam_bulk2 = adm.fam_id("批量改名")
        r = u.post("/api/bulk", {"ids": bid[:2], "action": "family", "value": fam_bulk2})
        R.eq(r.status, 200, "批量改专题")
        r = u.get(f"/api/doc/{bid[0]}")
        R.eq((r.data or {}).get("family"), "批量改名", "批量改专题已生效")
        # 不存在的专题要被拒（否则会造出孤儿专题）
        r = u.post("/api/bulk", {"ids": bid[:2], "action": "family",
                                 "value": "不存在的专题xyz"})
        R.eq(r.status, 400, "批量改到不存在的专题被拒")

        # bulk 加标签
        r = u.post("/api/bulk", {"ids": bid[:2], "action": "tags", "value": "批量标签"})
        R.eq(r.status, 200, "批量加标签")
        r = u.get(f"/api/doc/{bid[0]}")
        R.check("批量标签" in ((r.data or {}).get("tags") or []),
                "批量标签已写入")

        # bulk 加入合集
        r = u.post("/api/collections", {"name": "批量合集"})
        bc = (r.data or {}).get("id", "")
        if bc:
            r = u.post("/api/bulk", {"ids": bid, "action": "collection", "value": bc})
            R.eq(r.status, 200, "批量加入合集")

        # 打包下载（表单方式，与前端一致）
        b = "----zip" + str(int(time.time() * 1e6))
        body = (f"--{b}\r\n"
                'Content-Disposition: form-data; name="ids"\r\n\r\n'
                + ",".join(bid) + f"\r\n--{b}--\r\n").encode()
        r = u.request("POST", "/api/download-zip", body=body,
                      headers={"Content-Type":
                               f"multipart/form-data; boundary={b}"})
        R.eq(r.status, 200, "打包下载返回 200")
        R.check("zip" in r.ctype, "Content-Type 是 zip", f"实际 {r.ctype}")
        cd = r.headers.get("Content-Disposition") or ""
        R.check("filename*=UTF-8''" in cd, "文件名做 RFC 5987 编码")
        # 校验真的是 zip 且包含 3 个文件
        try:
            zf = zipfile.ZipFile(io.BytesIO(r.body))
            names = zf.namelist()
            R.check(len(names) >= 3, f"zip 内含 {len(names)} 个文件")
            R.check(all("批量测试" in n for n in names), "zip 内文件名正确")
        except Exception as e:
            R.bad("zip 包可解析", f"{type(e).__name__}: {e}")

        # JSON 入参
        r = u.post("/api/download-zip", {"ids": bid})
        R.check(r.status == 200 and "zip" in r.ctype, "JSON 入参也能打包")

        # 空选择
        r = u.post("/api/download-zip", {"ids": []})
        R.eq(r.status, 400, "空选择返回 400")

        # 别人的文档不能打包（无 download 权限的 viewer 也不能）
        r = u.post("/api/download-zip", {"ids": bid})
        R.eq(r.status, 200, "有下载权限可打包")

        # bulk 删除 + 审计留痕（这条是 2026-12-22 线上发现的缺口：
        # 单份删除记审计，批量删除没记，导致「谁删了什么」查不到）
        r = u.post("/api/bulk", {"ids": bid, "action": "delete"})
        R.eq(r.status, 200, "批量删除")
        R.eq((r.data or {}).get("done"), len(bid), "返回实际删除份数")

        time.sleep(1)
        r = adm.get("/api/admin/audit?action=delete&days=1&limit=50")
        audited = [x.get("target_id") for x in ((r.data or {}).get("items") or [])]
        R.check(all(i in audited for i in bid),
                "批量删除逐份写入审计", f"审计到 {len(audited)} 条，期望含 {len(bid)} 份")

    # ══════════════════════════════════════════════════════
    R.section("L. 标签管理与阅读统计")

    r = adm.get("/api/admin/tags")
    R.eq(r.status, 200, "标签清单可读")
    R.check("total_tags" in (r.data or {}), "返回标签总数")

    # 打标签再改名
    tid = u.upload_id("标签测试.txt", "标签测试内容".encode())
    time.sleep(3)
    if tid:
        u.post(f"/api/doc/{tid}/update", {"tags": ["旧标签名", "保留标签"]})
        r = adm.post("/api/admin/tags/rename", {"from": "旧标签名", "to": "保留标签"})
        R.eq(r.status, 200, "标签改名/合并")
        R.check((r.data or {}).get("updated", 0) >= 1, "改名影响至少 1 份文档")
        r = u.get(f"/api/doc/{tid}")
        tags = (r.data or {}).get("tags") or []
        R.check(tags.count("保留标签") == 1 and "旧标签名" not in tags,
                "合并后标签去重", f"实际 {tags}")

        import urllib.parse as _up
        r = adm.delete("/api/admin/tags?name=" + _up.quote("保留标签"))
        R.eq(r.status, 200, "删除标签")
        r = u.get(f"/api/doc/{tid}")
        R.check("保留标签" not in ((r.data or {}).get("tags") or []),
                "标签已从文档摘除")

    # 阅读统计
    u.get(f"/api/doc/{tid}" if tid else "/api/docs?limit=1")
    time.sleep(1)
    r = adm.get("/api/admin/popular?days=30&limit=10")
    R.eq(r.status, 200, "阅读统计可读")
    d = r.data or {}
    R.check("total_views" in d and "items" in d, "统计返回总览与榜单")
    r = u.get("/api/admin/popular")
    R.eq(r.status, 403, "普通用户看不了阅读统计")

    return ctx