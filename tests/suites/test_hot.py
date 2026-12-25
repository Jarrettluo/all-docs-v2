"""用例集：热榜（/api/hot）与顶栏/热榜页的真实路径。"""
from __future__ import annotations

import time

PW = "Test1234!"


def run(c: "Client", R: "Report", ctx: dict):
    adm = c.as_user("13800000001", PW)
    u = c.as_user("13800000002", PW)

    # ══════════════════════════════════════════════════════
    R.section("P. 热榜")

    # 形状：三个窗口、文档榜、专题榜、总览
    r = u.get("/api/hot")
    R.eq(r.status, 200, "热榜接口可读")
    d = r.data or {}
    R.check(set(d.get("windows") or []) == {1, 7, 30},
            "时间窗为 1/7/30", f"实际 {d.get('windows')}")
    R.eq(d.get("days"), 7, "默认时间窗为 7 天")
    for k in ("docs", "families", "summary"):
        R.check(k in d, f"热榜返回 {k}")
    R.check("readers" in (d.get("summary") or {})
            and "views" in (d.get("summary") or {}),
            "总览含读者数与浏览次数")

    # 非法窗口一律回落 7 天（防止超大值把整张审计表扫一遍）
    for bad in ("0", "999", "abc"):
        r = u.get(f"/api/hot?days={bad}")
        R.eq((r.data or {}).get("days"), 7, f"days={bad} 回落为 7 天")

    # 上限：limit 被夹到 1..50
    r = u.get("/api/hot?limit=9999")
    R.check(len((r.data or {}).get("docs") or []) <= 50,
            "limit 超过上限被夹住",
            f"实际 {len(((r.data or {}).get('docs') or []))}")
    r = u.get("/api/hot?limit=0")
    R.check(len((r.data or {}).get("docs") or []) >= 1, "limit=0 至少返回一条")

    # 需要一个有阅读记录的文档：读一份 → 该文档应出现在 24 小时榜里
    did = (ctx.get("ids") or {}).get("txt") or ""
    R.check(bool(did), "已有可读文档（前置用例播种）")
    if did:
        before = u.get("/api/doc/" + did)          # 打开阅读页 → 记 view
        R.eq(before.status, 200, "打开文档（产生一条 view 审计）")
        time.sleep(0.4)
        hot = u.get("/api/hot?days=1&limit=50")
        ids = [x.get("id") for x in ((hot.data or {}).get("docs") or [])]
        R.check(did in ids, "刚看过的文档进入 24 小时热榜",
                f"榜单里没有 {did}（共 {len(ids)} 条）")

        row = next((x for x in ((hot.data or {}).get("docs") or [])
                    if x.get("id") == did), {})
        R.check(int(row.get("views") or 0) >= 1, "热榜行带浏览次数")
        R.check(int(row.get("readers") or 0) >= 1, "热榜行带读者数")
        R.check(bool(row.get("display_title")), "热榜行带 display_title（含扩展名）")

    # 专题榜：热门专题带份数，且都能点开（id 有效）
    fams = (u.get("/api/hot?days=30&limit=10").data or {}).get("families") or []
    if fams:
        R.check(all(f.get("id") for f in fams), "热门专题都带 id")
        R.check(all("total" in f for f in fams), "热门专题带份数")
        fid = fams[0]["id"]
        r = u.get(f"/api/families/{fid}")
        R.eq(r.status, 200, "热门专题可打开")
        R.check(int(fams[0].get("readers") or 0) >= 1, "热门专题带读者数")
    else:
        R.ok("暂无热门专题（跳过专题榜断言）")

    # 查看 /api/hot 的每个人都要登录：匿名拿不到（会漏出全站阅读热度）
    anon = c.anon()
    r = anon.get("/api/hot")
    R.eq(r.status, 401, "未登录取不到热榜")

    # 页面路由：/hot 与 /topics 都是真实路径（刷新/分享都停在原地）
    for path, title_key in (("/hot", "热榜"), ("/topics", "专题")):
        r = adm.get(path)
        R.eq(r.status, 200, f"{path} 页面可打开")
        body = r.body.decode("utf-8", "replace")
        R.check('id="viewHot"' in body or 'id="viewTopics"' in body,
                f"{path} 吐出的是同一个 SPA 外壳")
        R.check('id="navHot"' in body and 'id="navTopics"' in body,
                f"{path} 顶栏有主导航（专题 / 热榜）")

    # 普通用户也能读（热榜是全站公开信息，不是管理功能）
    r = u.get("/api/hot?days=30")
    R.eq(r.status, 200, "普通用户可读热榜")

    # admin_only 专题里的文档不该出现在普通用户的热榜里
    # （只藏标题不藏计数也等于泄露「有个你无权看的专题很热」）
    fam_admin = adm.fam_id("热榜密级专题", visibility="admin_only")
    R.check(bool(fam_admin), "建一个 admin_only 专题")
    if fam_admin:
        secret = u.upload_id("热榜密级文档.txt",
                             "只有管理员能看的文档内容。".encode(),
                             family_id=fam_admin)
        if secret:
            time.sleep(4)
            adm.get("/api/doc/" + secret)          # 管理员先看一眼 → 记 view
            time.sleep(0.4)
            pub = [x.get("id") for x in
                   ((u.get("/api/hot?days=1&limit=50").data or {}).get("docs") or [])]
            R.check(secret not in pub, "普通用户热榜不含 admin_only 文档",
                    f"泄露：{secret} 出现在普通用户榜单里")
            own = [x.get("id") for x in
                   ((adm.get("/api/hot?days=1&limit=50").data or {}).get("docs") or [])]
            R.check(secret in own, "管理员热榜能看到 admin_only 文档")
            pub_fams = [f.get("id") for f in
                        ((u.get("/api/hot?days=1&limit=10").data or {}).get("families") or [])]
            R.check(fam_admin not in pub_fams, "普通用户专题榜不含 admin_only 专题")
        else:
            R.bad("上传密级文档", "upload 未返回 id")
    else:
        R.bad("建 admin_only 专题", "POST /api/families 未返回 id")
