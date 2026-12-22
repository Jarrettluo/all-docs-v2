"""用例集：认证、会话、权限、用户管理。"""
from __future__ import annotations

import time

PW = "Test1234!"


def run(c: "Client", R: "Report", ctx: dict | None = None):
    # ══════════════════════════════════════════════════════
    R.section("A. 认证与会话")

    # 未登录访问受保护资源
    r = c.get("/api/docs")
    R.eq(r.status, 401, "未登录访问 /api/docs 返回 401")
    r = c.get("/api/me")
    R.eq(r.status, 401, "未登录访问 /api/me 返回 401")
    r = c.get("/admin")
    R.check(r.status in (302, 303, 401), "未登录访问 /admin 被挡",
            f"实际 {r.status}")

    # 注册第一个用户 = 管理员
    r = c.post("/api/register", {"username": "13800000001", "password": PW})
    R.eq(r.status, 200, "注册首个用户成功")
    r = c.get("/api/me")
    me = r.data or {}
    R.eq(me.get("role"), "admin", "首个用户自动是管理员")
    R.check(len(me.get("perms") or []) == 6, "管理员拥有全部 6 项权限",
            f"实际 {me.get('perms')}")

    # 重复注册
    c2 = type(c)(c.base)
    r = c2.post("/api/register", {"username": "13800000001", "password": PW})
    R.eq(r.status, 400, "重复用户名注册被拒")

    # 密码强度 / 长度
    r = c2.post("/api/register", {"username": "13800000099", "password": "123"})
    R.check(r.status == 400, "过短密码被拒", f"实际 {r.status}")

    # 用户名规则（手机号或邮箱）
    r = c2.post("/api/register", {"username": "not-a-phone", "password": PW})
    R.check(r.status == 400, "非法用户名格式被拒", f"实际 {r.status}")
    r = c2.post("/api/register",
                {"username": "user@example.com", "password": PW})
    R.eq(r.status, 200, "邮箱格式用户名可注册")

    # 登录
    c3 = type(c)(c.base)
    r = c3.post("/api/login", {"username": "13800000001", "password": "wrong"})
    R.check(r.status in (401, 403), "错误密码登录被拒", f"实际 {r.status}")
    r = c3.post("/api/login", {"username": "13800000001", "password": PW})
    R.eq(r.status, 200, "正确密码登录成功")
    r = c3.get("/api/me")
    R.check(bool((r.data or {}).get("username")), "登录后 /api/me 返回用户信息")

    # auth/state
    r = c.get("/api/auth/state")
    d = r.data or {}
    R.check(d.get("authed") is True, "auth/state 报告已登录")
    R.check(d.get("needs_bootstrap") is False, "auth/state 报告已初始化")
    r = type(c)(c.base).get("/api/auth/state")
    R.check(((r.data or {}).get("authed")) is False, "未登录时 auth/state authed=false")

    # 登出
    c4 = c.as_user("13800000001", PW)
    r = c4.post("/api/logout")
    R.eq(r.status, 200, "登出接口成功")
    r = c4.get("/api/me")
    R.eq(r.status, 401, "登出后会话失效")

    # 改密
    c5 = c.as_user("13800000001", PW)
    r = c5.post("/api/me/password", {"old": "bad", "new": "NewPass123"})
    R.eq(r.status, 403, "改密时旧密码错误被拒")
    r = c5.post("/api/me/password", {"old": PW, "new": "123"})
    R.check(r.status == 400, "改密时新密码过短被拒", f"实际 {r.status}")
    r = c5.post("/api/me/password", {"old": PW, "new": "NewPass123"})
    R.eq(r.status, 200, "改密成功")
    r = type(c)(c.base).post("/api/login",
                             {"username": "13800000001", "password": "NewPass123"})
    R.eq(r.status, 200, "新密码可登录")
    r = type(c)(c.base).post("/api/login",
                             {"username": "13800000001", "password": PW})
    R.check(r.status in (401, 403), "旧密码已失效")
    # 改回去，后续用例继续用 PW
    c5.post("/api/me/password", {"old": "NewPass123", "new": PW})

    # ══════════════════════════════════════════════════════
    R.section("B. 用户管理与角色权限")

    adm = c.as_user("13800000001", PW)

    # 建三个不同角色的用户
    r = adm.post("/api/users", {"username": "13800000002", "password": PW,
                                "role": "user", "nickname": "普通用户"})
    R.eq(r.status, 200, "管理员创建普通用户")
    u_user_id = (r.data or {}).get("id", "")

    r = adm.post("/api/users", {"username": "13800000003", "password": PW,
                                "role": "viewer", "nickname": "只读用户"})
    R.eq(r.status, 200, "管理员创建只读用户")
    u_viewer_id = (r.data or {}).get("id", "")

    r = adm.post("/api/users", {"username": "13800000004", "password": PW,
                                "role": "user", "nickname": "自定义权限"})
    R.eq(r.status, 200, "管理员创建第三个用户")
    u_custom_id = (r.data or {}).get("id", "")

    # 非法角色
    r = adm.post("/api/users", {"username": "13800000005", "password": PW,
                                "role": "superuser"})
    R.eq(r.status, 400, "非法角色被拒")

    # 列表
    r = adm.get("/api/users")
    items = (r.data or {}).get("items") or []
    R.check(len(items) >= 4, "用户列表返回全部用户", f"实际 {len(items)}")
    R.check(all("password_hash" not in u for u in items),
            "用户列表不含口令哈希")

    # 普通用户不能访问用户管理
    u_user = c.as_user("13800000002", PW)
    r = u_user.get("/api/users")
    R.eq(r.status, 403, "普通用户访问用户列表返回 403")
    r = u_user.post("/api/users", {"username": "13800000077", "password": PW})
    R.eq(r.status, 403, "普通用户创建用户返回 403")

    # 角色默认权限
    r = u_user.get("/api/me")
    perms = (r.data or {}).get("perms") or []
    R.check("manage" not in perms, "普通用户没有 manage 权限")
    R.check("view" in perms and "upload" in perms, "普通用户有 view+upload")

    v = c.as_user("13800000003", PW)
    r = v.get("/api/me")
    vperms = (r.data or {}).get("perms") or []
    R.check(set(vperms) == {"view", "download"}, "只读用户只有 view+download",
            f"实际 {vperms}")

    # 只读用户不能上传
    r = v.upload("只读尝试.txt", b"viewer should not upload")
    files = ((r.data or {}).get("files") or [{}])
    R.check(r.status == 403 or (files and files[0].get("error")),
            "只读用户上传被拒", f"status={r.status}")

    # 自定义权限：只给 view + upload，去掉 download
    r = adm.post(f"/api/users/{u_custom_id}/update", {"perms": ["view", "upload"]})
    R.eq(r.status, 200, "管理员可设置自定义权限")
    cu = c.as_user("13800000004", PW)
    r = cu.get("/api/me")
    cperms = (r.data or {}).get("perms") or []
    R.check(set(cperms) == {"view", "upload"}, "自定义权限生效",
            f"实际 {cperms}")

    # 非法权限值
    r = adm.post(f"/api/users/{u_custom_id}/update", {"perms": ["hack"]})
    R.eq(r.status, 400, "未知权限值被拒")

    # 恢复跟随角色
    r = adm.post(f"/api/users/{u_custom_id}/update", {"perms": None})
    R.eq(r.status, 200, "传 null 可恢复为跟随角色")

    # 停用/启用
    r = adm.post(f"/api/users/{u_user_id}/update", {"enabled": False})
    R.eq(r.status, 200, "停用用户成功")
    r = type(c)(c.base).post("/api/login",
                             {"username": "13800000002", "password": PW})
    R.check(r.status in (401, 403), "停用后无法登录", f"实际 {r.status}")

    # 已登录会话也被立刻踢掉（每次读库）
    r = u_user.get("/api/me")
    R.eq(r.status, 401, "停用后旧会话立即失效")

    r = adm.post(f"/api/users/{u_user_id}/update", {"enabled": True})
    R.eq(r.status, 200, "重新启用用户")
    u_user = c.as_user("13800000002", PW)
    R.check(u_user.get("/api/me").status == 200, "启用后可正常登录")

    # 最后一个管理员不能降级
    r = adm.post("/api/users", {"username": "13800000006", "password": PW,
                                "role": "admin"})
    adm2_id = (r.data or {}).get("id", "")
    adm2 = c.as_user("13800000006", PW)
    r = adm2.post(f"/api/users/{adm2_id}/update", {"role": "user"})
    R.eq(r.status, 200, "有两个管理员时，其中一个可以降级")
    # 现在只剩 13800000001 是管理员
    r = adm.post(f"/api/users/{(c.get('/api/me').data or {}).get('id')}/update",
                 {"role": "user"})
    R.check(r.status == 400, "最后一个管理员不能被降级", f"实际 {r.status} {r.msg}")

    # 删除用户：文档不连带删除，owner 置空
    r = adm.delete(f"/api/users/{u_viewer_id}")
    R.eq(r.status, 200, "删除用户成功")
    r = adm.get("/api/users")
    names = [u.get("username") for u in ((r.data or {}).get("items") or [])]
    R.check("13800000003" not in names, "删除后用户不在列表")

    # 不存在用户
    r = adm.delete("/api/users/notexist123")
    R.check(r.status == 404, "删除不存在的用户返回 404", f"实际 {r.status}")

    return {"adm": adm, "u_user": u_user,
            "u_user_id": u_user_id, "u_custom_id": u_custom_id}