"""用例集：分享链接（含密码、专题分享、访问凭证）。"""
from __future__ import annotations

import time

PW = "Test1234!"
SHARE_PW = "share-pass-9911"   # 分享口令（独立于登录口令，便于断言）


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

    return ctx