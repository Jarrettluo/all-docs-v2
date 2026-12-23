"""用例集：分享链接（含密码、专题分享、访问凭证）。"""
from __future__ import annotations

import io
import re
import time
import urllib.parse
import zipfile

PW = "Test1234!"
SHARE_PW = "share-pass-9911"   # 分享口令（独立于登录口令，便于断言）


def _mini_pdf(tag: bytes) -> bytes:
    """最小合法 PDF（手写结构，不依赖库）。

    tag 只用来让每份内容的 sha256 不同（重复文件会被去重成同一份）。
    """
    return (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
        b"4 0 obj<</Length 54>>stream\n"
        b"BT /F1 14 Tf 20 100 Td (Mini PDF " + tag + b") Tj ET\n"
        b"endstream endobj\n"
        b"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
        b"trailer<</Root 1 0 R>>\n%%EOF\n"
    )


def run(c: "Client", R: "Report", ctx: dict):
    adm = c.as_user("13800000001", PW)
    u = c.as_user("13800000002", PW)
    u2 = c.as_user("13800000004", PW)
    ids = ctx.get("ids") or {}

    fam_share = adm.fam_id("分享自测")
    did = u.upload_id("分享测试文档.txt",
                      "这是用于分享测试的文档内容，需要足够长度以便验证。".encode(),
                      family_id=fam_share)
    time.sleep(4)

    # ══════════════════════════════════════════════════════
    R.section("G. 分享链接")

    if not did:
        R.bad("分享测试文档上传", "上传失败")
        return ctx

    # 无密码分享
    r = u.post(f"/api/doc/{did}/share", {"days": 7})
    R.eq(r.status, 200, "创建无密码分享")
    tok_open = (r.data or {}).get("token", "")
    R.check(bool(tok_open), "返回分享 token", f"实际 {tok_open!r}")

    # 有密码分享
    r = u.post(f"/api/doc/{did}/share",
               {"days": 3, "password": SHARE_PW, "max_downloads": 5,
                "note": "内部资料"})
    R.eq(r.status, 200, "创建带密码分享")
    tok_pw = (r.data or {}).get("token", "")
    sid_pw = (r.data or {}).get("id", "")

    # 永久分享
    r = u.post(f"/api/doc/{did}/share", {"days": 0})
    R.eq(r.status, 200, "创建永久分享")
    R.check((r.data or {}).get("permanent") is True or
            not (r.data or {}).get("expires_at"), "永久分享无过期时间")

    # 非法天数
    r = u.post(f"/api/doc/{did}/share", {"days": -5})
    R.check(r.status in (200, 400), "非法天数不导致 500", f"实际 {r.status}")

    # 公开信息
    pub = type(c)(c.base)
    r = pub.get(f"/api/s/{tok_pw}")
    d = r.data or {}
    R.eq(r.status, 200, "公开读取分享信息")
    R.eq(d.get("has_password"), True, "分享信息标注有密码")
    R.check(bool((d.get("doc") or {}).get("display_title")),
            "分享信息含带扩展名的标题")
    R.check("password_hash" not in str(d), "分享信息不含密码哈希")

    # 不存在的 token
    r = pub.get("/api/s/nosuchtoken")
    R.eq(r.status, 404, "不存在的分享返回 404")

    # 无密码分享：可直接 verify
    r = pub.post(f"/api/s/{tok_open}/verify", {"password": ""})
    R.eq(r.status, 200, "无密码分享可直接校验通过")
    R.check(bool((r.data or {}).get("download")), "返回下载直链")
    R.check(bool((r.data or {}).get("preview")), "返回预览直链")
    ck_open = r.cookie

    # 带密码分享：错误密码
    r = pub.post(f"/api/s/{tok_pw}/verify", {"password": "definitely-wrong"})
    R.eq(r.status, 403, "错误密码被拒")
    R.check(not r.cookie.startswith("ad_sh_"), "密码错误不下发访问凭证")

    # 带密码分享：正确密码
    r = pub.post(f"/api/s/{tok_pw}/verify", {"password": SHARE_PW})
    R.eq(r.status, 200, "正确密码通过")
    ck_pw = r.cookie
    R.check(ck_pw.startswith("ad_sh_" + tok_pw),
            "种下分享访问凭证 ad_sh_<token>", f"实际 {ck_pw[:24]}")

    # 预览直链可用
    prev = (r.data or {}).get("preview") or ""
    if prev:
        rr = pub.get(prev)
        R.check(rr.status == 200 and len(rr.body) > 0,
                "预览直链可访问且非空",
                f"status={rr.status} size={len(rr.body)}")

    # ---- 凭证链路（这次报的 bug 的回归保护）----
    R.section("G2. 分享在线浏览（凭证链路）")

    # 带凭证 → view 200
    r = pub.get(f"/s/{tok_pw}/view", cookie=ck_pw)
    R.eq(r.status, 200, "带凭证可进入在线浏览")
    R.check("reader" in r.body.decode("utf-8", "ignore")[:4000],
            "浏览器返回的是阅读页")

    # 无凭证 → 302。
    # 必须用全新 client：pub 已经在上面 verify 过了，带着 ad_sh_ 凭证，
    # 复用它测「无凭证」等于自己给自己放行（第一版就这么误判的）。
    fresh = c.anon()
    r = fresh.get(f"/s/{tok_pw}/view")
    R.eq(r.status, 302, "无凭证访问 view 被挡回")

    # 仅凭 token（无凭证）读页面 → 必须 401
    r = fresh.get(f"/api/doc/{did}/page/1?share={tok_pw}")
    R.eq(r.status, 401, "仅凭 token 读不到内容（密码不可绕过）")

    # 带凭证读页面 → 200
    r = pub.get(f"/api/doc/{did}/page/1?share={tok_pw}", cookie=ck_pw)
    R.eq(r.status, 200, "带凭证可读页面")

    # 伪造凭证
    r = pub.get(f"/api/doc/{did}/page/1?share={tok_pw}",
                cookie=f"ad_sh_{tok_pw}=9999999999.deadbeef")
    R.eq(r.status, 401, "伪造凭证被拒")

    # 凭证不能跨分享复用：拿 A 的凭证去读 B 的分享必须失败。
    # 注意要用「两个都有密码的分享」来测 —— 无密码分享本来就不需要凭证，
    # 拿它当对照组会得到 200，那是正确行为，不是漏洞。
    r = u.post(f"/api/doc/{did}/share", {"days": 3, "password": SHARE_PW + "x"})
    tok_pw2 = (r.data or {}).get("token", "")
    if tok_pw2:
        r = pub.get(f"/api/doc/{did}/page/1?share={tok_pw2}", cookie=ck_pw)
        R.eq(r.status, 401, "凭证不能跨分享复用")

    # 无密码分享：凭证链路也走通
    r = pub.get(f"/s/{tok_open}/view", cookie=ck_open)
    R.eq(r.status, 200, "无密码分享也可在线浏览")

    # ---- 分享管理 ----
    R.section("G3. 分享管理")

    r = u.get("/api/shares")
    items = (r.data or {}).get("items") or []
    R.check(any(x.get("token") == tok_pw for x in items),
            "分享列表包含自己创建的分享")

    # 别人看不到我的分享
    r = u2.get("/api/shares")
    items2 = (r.data or {}).get("items") or []
    R.check(all(x.get("token") != tok_pw for x in items2),
            "他人看不到我的分享")

    # 访问记录
    if sid_pw:
        r = u.get(f"/api/shares/{sid_pw}/visits")
        R.eq(r.status, 200, "可查看自己分享的访问记录")
        r = u2.get(f"/api/shares/{sid_pw}/visits")
        R.eq(r.status, 403, "他人查看我的分享访问记录被拒")

    # 某文档的分享列表
    r = u.get(f"/api/doc/{did}/shares")
    R.eq(r.status, 200, "可列出某文档的所有分享")

    # 撤销分享
    if sid_pw:
        r = u.delete(f"/api/shares/{sid_pw}")
        R.eq(r.status, 200, "撤销分享")
        r = pub.post(f"/api/s/{tok_pw}/verify", {"password": SHARE_PW})
        R.check(r.status in (404, 410), "撤销后链接失效",
                f"实际 {r.status}")

    # 下载次数限制
    r = u.post(f"/api/doc/{did}/share",
               {"days": 7, "max_downloads": 1})
    tok_lim = (r.data or {}).get("token", "")
    r = pub.get(f"/api/s/{tok_lim}/download")
    R.check(r.status in (200, 302), "第 1 次下载可用", f"实际 {r.status}")
    r = pub.get(f"/api/s/{tok_lim}/download")
    R.check(r.status in (403, 410), "超过次数后下载被拒",
            f"实际 {r.status}")

    # ---- 专题分享 ----
    R.section("G4. 专题分享")

    # 专题分享：先建专题（实体），再把文档挂进去
    fam = "专题分享自测"
    fam_share_id = adm.fam_id(fam)
    for i in range(2):
        u.upload(f"专题分享{i}.txt", f"专题分享内容 {i}".encode(),
                 family_id=fam_share_id)
    time.sleep(4)
    did_fam = u.upload_id("专题分享锚点.txt", "锚点文档".encode(),
                          family_id=fam_share_id)
    time.sleep(3)

    if did_fam:
        # 用 family_id 发起（权威绑定：改名不断链）
        r = u.post(f"/api/doc/{did_fam}/share",
                   {"scope": "family", "family_id": fam_share_id, "days": 7})
        R.eq(r.status, 200, "创建专题分享")
        d = r.data or {}
        tok_fam = d.get("token", "")
        R.eq(d.get("scope"), "family", "分享范围为 family")

        r = pub.get(f"/api/s/{tok_fam}")
        d2 = r.data or {}
        R.check((d2.get("member_count") or 0) >= 2,
                "专题分享包含多份成员",
                f"实际 {d2.get('member_count')}")
        R.check(bool(d2.get("members")), "专题分享返回成员列表")

    # 归属校验：不能分享别人的文档
    did_other = u2.upload_id("别人的文档.txt", "别人上传的".encode())
    time.sleep(3)
    if did_other:
        r = u.post(f"/api/doc/{did_other}/share", {"days": 1})
        R.eq(r.status, 403, "不能分享别人的文档")

    # ══════════════════════════════════════════════════════
    # G5. 专题分享 = 「压缩包」：逐份可读可下 + 整包可下
    # ══════════════════════════════════════════════════════
    R.section("G5. 专题分享（逐份浏览/下载 + 整包下载）")

    # 建一个新专题，三份文档：两份 pdf + 一份 md，测试顺序按 created_at
    fam2 = "专题压缩包自测"
    fam2_id = adm.fam_id(fam2)
    d1 = u.upload_id("压缩包A.pdf", _mini_pdf(b"A"), family_id=fam2_id)
    d2 = u.upload_id("压缩包B.pdf", _mini_pdf(b"B"), family_id=fam2_id)
    d3 = u.upload_id("压缩包C.md", "# 压缩包 C\n\n正文内容。".encode(), family_id=fam2_id)
    time.sleep(4)
    if not (d1 and d2 and d3):
        R.bad("专题压缩包测试文档上传", f"{d1} {d2} {d3}")
        return ctx

    r = u.post(f"/api/doc/{d1}/share", {"scope": "family", "family_id": fam2_id, "days": 7})
    R.eq(r.status, 200, "创建专题分享（压缩包）")
    tok_zip = (r.data or {}).get("token", "")

    r = pub.get(f"/api/s/{tok_zip}")
    info = r.data or {}
    mids = [m["id"] for m in (info.get("members") or [])]
    R.check(len(mids) == 3 and d1 in mids and d3 in mids,
            "专题分享返回全部 3 份成员", f"实际 {mids}")

    # 逐份：成员文档都能进阅读页
    for i, did_x in enumerate((d1, d2, d3)):
        r = pub.get(f"/s/{tok_zip}/view?doc={did_x}")
        R.eq(r.status, 200, f"专题分享可在线浏览第 {i + 1} 份")

    # 逐份：成员文档都能读页面内容（凭证链路 + 范围判定）
    r = pub.get(f"/api/doc/{d2}/page/1?share={tok_zip}")
    R.eq(r.status, 200, "专题分享可读成员文档的页面")

    # 越界：不在这个专题里的文档必须读不到
    r = pub.get(f"/api/doc/{did}/page/1?share={tok_zip}")
    R.eq(r.status, 401, "专题分享读不到包外文档")
    r = pub.get(f"/s/{tok_zip}/view?doc={did}")
    R.eq(r.status, 404, "专题分享不能浏览包外文档")
    r = pub.get(f"/api/s/{tok_zip}/download?doc={did}")
    R.eq(r.status, 404, "专题分享不能下载包外文档")

    # 逐份下载：端点按 doc 参数给对应文件，且文件名带扩展名
    r = pub.get(f"/api/s/{tok_zip}/download?doc={d3}")
    R.eq(r.status, 302, "专题分享可单独下载某一份")
    loc = urllib.parse.unquote(r.headers.get("Location") or "")
    R.check("C.md" in loc, "单独下载用的是那一份自己的文件名", f"实际 {loc[:120]}")
    r = pub.get(f"/api/s/{tok_zip}/download?doc={d1}")
    loc1 = urllib.parse.unquote(r.headers.get("Location") or "")
    R.check("A.pdf" in loc1, "不同成员拿到不同文件", f"实际 {loc1[:120]}")

    # 整包下载：zip 里 3 个文件
    r = pub.get(f"/api/s/{tok_zip}/zip")
    R.eq(r.status, 200, "专题分享可整包下载")
    if r.status == 200:
        R.check("zip" in r.ctype, "整包响应是 zip", f"实际 {r.ctype}")
        try:
            zf = zipfile.ZipFile(io.BytesIO(r.body))
            names = zf.namelist()
            R.check(len(names) == 3, "整包 zip 内含 3 个文件", f"实际 {names}")
            R.check(any(n.endswith("A.pdf") for n in names)
                    and any(n.endswith("C.md") for n in names),
                    "整包 zip 内文件名带扩展名", f"实际 {names}")
        except Exception as e:
            R.bad("整包 zip 可解析", f"{type(e).__name__}: {e}")

    # 带密码的专题分享：未校验前不泄露清单，逐份/整包都要密码
    r = u.post(f"/api/doc/{d1}/share",
               {"scope": "family", "family_id": fam2_id, "days": 7,
                "password": SHARE_PW})
    tok_zip_pw = (r.data or {}).get("token", "")
    r = pub.get(f"/api/s/{tok_zip_pw}")
    d_l = r.data or {}
    R.eq(d_l.get("locked"), True, "带密码专题分享未校验时标记 locked")
    R.eq(len(d_l.get("members") or []), 0, "带密码专题分享未校验时不返回清单")
    r = pub.get(f"/api/s/{tok_zip_pw}/zip")
    R.eq(r.status, 403, "带密码专题分享整包下载需要密码")
    r = pub.get(f"/api/s/{tok_zip_pw}/download?doc={d2}")
    R.eq(r.status, 403, "带密码专题分享逐份下载需要密码")
    r = pub.post(f"/api/s/{tok_zip_pw}/verify", {"password": SHARE_PW})
    ck_zip = r.cookie
    r = pub.get(f"/api/s/{tok_zip_pw}", cookie=ck_zip)
    R.eq(len((r.data or {}).get("members") or []), 3, "校验后可拿到专题清单")
    r = pub.get(f"/api/s/{tok_zip_pw}/zip", cookie=ck_zip)
    R.eq(r.status, 200, "带凭证可整包下载")

    # 单文档分享：同专题的其它文档不在授权范围 → siblings 为空
    r = u.post(f"/api/doc/{d1}/share", {"days": 7})
    tok_one = (r.data or {}).get("token", "")
    r = pub.get(f"/api/doc/{d1}?share={tok_one}", cookie=ck_open)
    # 用分享凭证读详情：单分享不该带出同专题其它文档
    d_one = r.data or {}
    R.eq(d_one.get("siblings"), [], "单文档分享不列同专题其它文档")
    r = pub.get(f"/s/{tok_one}/view?doc={d2}")
    R.eq(r.status, 404, "单文档分享不能改 doc 参数看别的文档")

    # verify 返回的是「服务端下载端点」而不是可反复用的预签名直链 ——
    # 否则拿到直链就能在 900 秒内无限下载，下载次数限制形同虚设。
    r = pub.post(f"/api/s/{tok_zip}/verify", {"password": ""})
    pv = (r.data or {}).get("preview") or ""
    dl = (r.data or {}).get("download") or ""
    R.check(dl.endswith(f"/api/s/{tok_zip}/download"),
            "verify 返回服务端下载端点（不是预签名直链）", f"实际 {dl[:160]}")
    R.check("/s/" in pv and pv.endswith("/view"), "verify 返回站内预览地址",
            f"实际 {pv[:160]}")
    r = pub.get(dl)
    R.eq(r.status, 302, "下载端点可用")
    loc = urllib.parse.unquote(r.headers.get("Location") or "")
    R.check(bool(re.search(r"\.(pdf|md)", loc)),
            "下载端点 302 到带扩展名的对象存储文件", f"实际 {loc[:160]}")

    # ══════════════════════════════════════════════════════
    # G6. 下载次数限制（必须真的限住）
    # ══════════════════════════════════════════════════════
    R.section("G6. 下载次数限制（真的限住）")

    # 单份分享：上限 2 次。第 3 次无论怎么走都必须被拒。
    r = u.post(f"/api/doc/{did}/share", {"days": 7, "max_downloads": 2})
    tok_lim2 = (r.data or {}).get("token", "")
    r = pub.post(f"/api/s/{tok_lim2}/verify", {"password": ""})
    dl2 = (r.data or {}).get("download") or ""
    R.check(bool(dl2), "拿到下载端点")
    R.eq(pub.get(dl2).status, 302, "第 1 次下载成功")
    R.eq(pub.get(dl2).status, 302, "第 2 次下载成功")
    r = pub.get(dl2)
    R.check(r.status in (403, 410), "第 3 次下载被拒", f"实际 {r.status}")
    # 再 verify 一次拿到的还是端点不是直链 —— 拿不到可绕过的预签名 URL
    r = pub.post(f"/api/s/{tok_lim2}/verify", {"password": ""})
    dl2b = (r.data or {}).get("download") or ""
    R.check(dl2b.endswith("/download") and "X-Amz" not in dl2b,
            "次数用完后 verify 也不会吐预签名直链", f"实际 {dl2b[:160]}")
    R.check(pub.get(dl2b).status in (403, 410), "再走一次端点仍被拒")

    # 专题分享：整包下载也计数，上限 1 次
    r = u.post(f"/api/doc/{d1}/share",
               {"scope": "family", "family_id": fam2_id, "days": 7,
                "max_downloads": 1})
    tok_fz = (r.data or {}).get("token", "")
    r = pub.get(f"/api/s/{tok_fz}/zip")
    R.eq(r.status, 200, "专题整包第 1 次下载成功")
    r = pub.get(f"/api/s/{tok_fz}/zip")
    R.check(r.status in (403, 410), "专题整包第 2 次下载被拒", f"实际 {r.status}")

    # 管理端分享列表：能看出是谁分享的，且时间字段是格式化好的
    r = adm.get("/api/shares?all=1")
    items = (r.data or {}).get("items") or []
    R.check(any(x.get("created_by_name") for x in items),
            "管理端分享列表带分享人", f"实际 {[x.get('created_by_name') for x in items][:4]}")
    R.check(any(x.get("days_left") is not None for x in items
                if not x.get("permanent")),
            "管理端分享带剩余天数（详情里不再显示问号）")
    R.check(all(x.get("expires_at_text") for x in items
                if not x.get("permanent")),
            "管理端分享带格式化过期时间")

    return ctx