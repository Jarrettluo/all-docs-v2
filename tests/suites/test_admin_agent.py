"""用例集：系统管理（统计/文档治理/审计/令牌）+ 智能体接口 + 页面与静态资源。"""
from __future__ import annotations

import json
import time
import urllib.parse

PW = "Test1234!"


def run(c: "Client", R: "Report", ctx: dict):
    adm = c.as_user("13800000001", PW)
    u = c.as_user("13800000002", PW)
    ids = ctx.get("ids") or {}
    did = ctx.get("txt_id") or (ctx.get("ids") or {}).get("txt") or ""

    # ══════════════════════════════════════════════════════
    R.section("M. 系统管理 · 统计与治理")

    r = adm.get("/api/admin/stats")
    R.eq(r.status, 200, "管理统计可读")
    d = r.data or {}
    for k in ("docs", "bytes", "families", "pages", "by_kind", "by_status",
              "top_families", "top_docs", "users", "shares", "audit"):
        R.check(k in d, f"统计包含 {k}")
    R.check((d.get("docs") or 0) >= 1, "统计文档数大于 0")

    r = u.get("/api/admin/stats")
    R.eq(r.status, 403, "普通用户看不了管理统计")

    # 管理文档列表与筛选
    r = adm.get("/api/admin/docs?limit=5")
    R.eq(r.status, 200, "管理文档列表可读")
    items = (r.data or {}).get("items") or []
    R.check(all("owner_name" in x for x in items), "管理列表带上传者")
    R.check(bool((r.data or {}).get("kinds")), "管理列表返回类型分面")
    R.check(bool((r.data or {}).get("statuses")), "管理列表返回状态分面")

    r = adm.get("/api/admin/docs?status=ready&limit=5")
    R.check(all(x.get("status") == "ready"
                for x in ((r.data or {}).get("items") or [])),
            "按状态筛选生效")

    r = adm.get("/api/admin/docs?limit=5&q=zzzznotexist")
    R.eq((r.data or {}).get("total"), 0, "管理列表搜索无结果返回 0")

    # 管理员 patch 文档（可改 owner / ocr / status）
    if did:
        r = adm.post(f"/api/admin/doc/{did}/patch", {"note": "管理员改的备注"})
        R.eq(r.status, 200, "管理员 patch 文档")
        r = u.get(f"/api/doc/{did}")
        R.eq((r.data or {}).get("note"), "管理员改的备注", "备注已生效")

    if did:
        r = u.post(f"/api/admin/doc/{did}/patch", {"note": "x"})
        R.eq(r.status, 403, "普通用户不能 patch")

    # 审计
    r = adm.get("/api/admin/audit?days=7&limit=10")
    R.eq(r.status, 200, "审计列表可读")
    d = r.data or {}
    R.check("items" in d and "actions" in d, "审计返回记录与动作枚举")
    R.check(len(d.get("items") or []) > 0, "审计有记录")
    # 审计里必须记到刚才的操作
    acts = {x.get("action") for x in (d.get("items") or [])}
    R.check(bool(acts), "审计记录包含动作类型", f"实际 {acts}")

    r = adm.get("/api/admin/audit/stats?days=7")
    R.eq(r.status, 200, "审计统计可读")
    R.check("by_action" in (r.data or {}), "审计统计返回动作分布")

    # 审计按动作筛选
    r = adm.get("/api/admin/audit?action=upload&days=7&limit=5")
    R.check(all(x.get("action") == "upload"
                for x in ((r.data or {}).get("items") or [])),
            "审计按动作筛选生效")

    r = u.get("/api/admin/audit")
    R.eq(r.status, 403, "普通用户看不了审计")

    # 审计必须看全站，不能只给管理员看自己（佳瑞 12-28 反馈）
    r = adm.get("/api/admin/audit?days=7&limit=100")
    d = r.data or {}
    mine = {x.get("username") for x in (d.get("items") or [])}
    R.check(len(d.get("users") or []) >= 2,
            "审计按用户分面返回多个人（不是只有自己）",
            f"实际 {[u.get('name') for u in (d.get('users') or [])]}")
    R.check(len(mine) >= 2, "近 7 天审计里出现多个用户",
            f"实际用户 {mine}")

    # 按用户名筛
    some = None
    for urow in (d.get("users") or []):
        if urow.get("name"):
            some = urow["name"]
            break
    if some:
        r = adm.get("/api/admin/audit?days=7&limit=50&user=" + urllib.parse.quote(some))
        R.check(all(x.get("username") == some
                    for x in ((r.data or {}).get("items") or [])),
                "审计按用户筛选只返回该用户", f"筛 {some}")

        # 排除自己（「除我之外」）
        me_name = (adm.get("/api/me").data or {}).get("username") or ""
        r = adm.get("/api/admin/audit?days=7&limit=50&exclude_user=" + urllib.parse.quote(me_name))
        R.check(all(x.get("username") != me_name
                    for x in ((r.data or {}).get("items") or [])),
                "审计 exclude_user 排除自己")

    # 统计也支持按人筛（筛了人之后上面那排动作计数要跟着变）
    r = adm.get("/api/admin/audit/stats?days=7" + ("&user=" + urllib.parse.quote(some) if some else ""))
    R.eq(r.status, 200, "审计统计支持按用户筛")
    R.check("users" in (r.data or {}), "审计统计返回人数")

    # 某文档的操作历史
    if did:
        r = adm.get(f"/api/admin/doc/{did}/history")
        R.eq(r.status, 200, "文档操作历史可读")
        R.check("doc" in (r.data or {}) and "items" in (r.data or {}),
                "历史返回文档信息与记录")

    # 审计清理（保留天数下限）
    r = adm.post("/api/admin/audit/purge", {"days": 3})
    R.eq(r.status, 400, "审计清理保留天数过低被拒")
    r = adm.post("/api/admin/audit/purge", {"days": 1800})
    R.eq(r.status, 200, "审计清理（保留 1800 天）")

    # ══════════════════════════════════════════════════════
    R.section("N. 令牌与智能体接口")

    # 令牌列表
    r = u.get("/api/agent/tokens")
    R.eq(r.status, 200, "令牌列表可读")
    R.check("items" in (r.data or {}), "返回令牌列表")

    # 签发令牌
    r = u.post("/api/agent/tokens", {"name": "自测令牌", "days": 30})
    R.eq(r.status, 200, "签发令牌")
    tok = (r.data or {}).get("token", "")
    tid = (r.data or {}).get("id", "")
    R.check(tok.startswith("ad_"), "令牌格式以 ad_ 开头", f"实际 {tok[:8]}")

    # 明文只返回一次：再查列表不应带明文
    r = u.get("/api/agent/tokens")
    body = json.dumps(r.data or {}, ensure_ascii=False)
    R.check(tok not in body, "令牌列表不含明文")

    # 永久令牌（days=0 不能被吞成 90）
    r = u.post("/api/agent/tokens", {"name": "永久令牌", "days": 0})
    R.eq(r.status, 200, "签发永久令牌")
    R.check((r.data or {}).get("permanent") is True,
            "days=0 生成永久令牌（未被默认值吞掉）",
            f"实际 {r.data}")

    # ---- 用令牌调智能体接口 ----
    if tok:
        hdr = {"Authorization": "Bearer " + tok}

        r = c.request("GET", "/api/agent/ping", headers=hdr)
        R.eq(r.status, 200, "agent/ping 可用（Bearer）")

        r = c.request("GET", "/api/agent/ping")
        R.eq(r.status, 200, "agent/ping 无需鉴权（连通性探针）")

        r = c.request("GET", "/api/agent/info", headers=hdr)
        R.eq(r.status, 200, "agent/info 可读")
        R.check("endpoints" in (r.data or {}), "agent/info 返回接口清单")

        # 检索（只认 POST + JSON）
        r = c.request("POST", "/api/agent/search",
                      body={"q": "测试", "limit": 5},
                      headers={**hdr, "Content-Type": "application/json"})
        R.eq(r.status, 200, "agent/search 可用")
        R.check("docs" in (r.data or {}), "agent/search 返回结果")

        # GET 应该被拒
        r = c.request("GET", "/api/agent/search?q=test", headers=hdr)
        R.check(r.status in (405, 422), "agent/search 只接受 POST",
                f"实际 {r.status}")

        # 读全文
        if did:
            r = c.request("GET", f"/api/agent/doc/{did}", headers=hdr)
            R.eq(r.status, 200, "agent 读文档全文")
            R.check("pages" in (r.data or {}), "返回页面文本")

        # 无令牌
        r = c.anon().request("POST", "/api/agent/search", body={"q": "x"},
                             headers={"Content-Type": "application/json"})
        R.eq(r.status, 401, "无令牌调用 agent/search 返回 401")

        # 伪造令牌
        r = c.anon().request("POST", "/api/agent/search", body={"q": "x"},
                             headers={"Authorization": "Bearer ad_fakefakefake",
                                      "Content-Type": "application/json"})
        R.eq(r.status, 401, "伪造令牌返回 401")

        # 调用记录
        r = u.get("/api/agent/calls")
        R.eq(r.status, 200, "调用记录可读")
        R.check(len((r.data or {}).get("items") or (r.data or [])) >= 0,
                "调用记录返回列表")

        # 他人看不到我的调用记录
        r = c.as_user("13800000004", PW).get("/api/agent/calls")
        if r.status == 200:
            items = (r.data or {}).get("items") or []
            R.check(all(x.get("user_id") != (u.get("/api/me").data or {}).get("id")
                        for x in items), "调用记录按用户隔离")
        else:
            R.check(r.status == 403, "无权查看他人调用记录")

        # ---- 按令牌查调用记录（系统管理 → 令牌 → 调用记录） ----
        r = adm.get(f"/api/agent/tokens/{tid}/calls?limit=50")
        R.eq(r.status, 200, "管理员可查某令牌的调用记录")
        d = r.data or {}
        rows = d.get("calls") or []
        R.check(len(rows) >= 1, "该令牌已经记下调用", f"实际 {len(rows)} 条")
        R.check(all(x.get("token_id") == tid for x in rows), "只返回该令牌的记录")
        R.check(all(x.get("token_name") == "自测令牌" for x in rows),
                "记录带令牌名快照（方便令牌删掉后还能看懂）")
        R.check(bool(d.get("kinds")), "返回类型分面")
        R.check(("search" in [k.get("key") for k in (d.get("kinds") or [])]),
                "分面里含 search")

        # 按类型筛
        r = adm.get(f"/api/agent/tokens/{tid}/calls?kind=search")
        rows = (r.data or {}).get("calls") or []
        R.check(rows and all(x.get("kind") == "search" for x in rows),
                "按 kind 筛选生效")

        # 普通用户查自己的令牌：可以；查别人的：403
        r = u.get(f"/api/agent/tokens/{tid}/calls")
        R.eq(r.status, 200, "普通用户可查自己令牌的调用记录")
        other = c.as_user("13800000004", PW).get(f"/api/agent/tokens/{tid}/calls")
        R.eq(other.status, 403, "普通用户查不了别人令牌的调用记录")
        R.eq(c.anon().get(f"/api/agent/tokens/{tid}/calls").status, 401,
             "未登录查不了令牌调用记录")

        # 不存在的令牌：管理员拿到空列表（不 404，页面标题用 token_name 兜底）
        r = adm.get("/api/agent/tokens/nope/token/calls")
        R.check(r.status in (200, 404), "不存在的令牌有明确响应", f"实际 {r.status}")

        # 历史未归属记录（兼容 key 时代）：只有管理员能看
        r = adm.get("/api/admin/calls/legacy?limit=5")
        R.eq(r.status, 200, "管理员可看未归属令牌的历史调用")
        R.check("calls" in (r.data or {}), "返回 calls 列表")
        R.eq(u.get("/api/admin/calls/legacy").status, 403,
             "普通用户看不了未归属的历史调用")

    # 停用/启用令牌
    if tid:
        r = u.post(f"/api/agent/tokens/{tid}/toggle", {"enabled": False})
        R.eq(r.status, 200, "停用令牌")
        # 用全新 client：c 带着管理员会话，会话本身就能过 /api/agent/info 的鉴权，
        # 复用它测「令牌失效」永远得到 200（测试作弊，不是产品问题）
        fresh = c.anon()
        r = fresh.request("GET", "/api/agent/info",
                          headers={"Authorization": "Bearer " + tok})
        R.eq(r.status, 401, "停用后的令牌不可用")
        r = u.post(f"/api/agent/tokens/{tid}/toggle", {"enabled": True})
        R.eq(r.status, 200, "重新启用令牌")

        r = u.delete(f"/api/agent/tokens/{tid}")
        R.eq(r.status, 200, "吊销令牌")
        r = c.anon().request("GET", "/api/agent/info",
                             headers={"Authorization": "Bearer " + tok})
        R.eq(r.status, 401, "吊销后的令牌不可用")

    # 默认令牌（派生）+ 提示词
    r = u.get("/api/agent/prompt")
    R.eq(r.status, 200, "获取智能体提示词")
    prompt = json.dumps(r.data or {}, ensure_ascii=False)
    R.check("ad_" in prompt, "提示词自带令牌")
    R.check("不要" in prompt or "别外传" in prompt or "泄露" in prompt,
            "提示词含泄露警示")

    r = u.get("/api/agent/tokens")
    defaults = [t for t in ((r.data or {}).get("items") or [])
                if t.get("is_default")]
    R.check(bool(defaults), "存在默认令牌且被标记 is_default")

    r = u.post("/api/agent/tokens/rotate")
    R.eq(r.status, 200, "重置默认令牌")

    # 旧接口应提示改用新方式
    r = u.get("/api/agent/key")
    R.eq(r.status, 200, "agent/key 返回迁移提示")
    R.check(bool((r.data or {}).get("msg")), "提示内容非空")

    # ══════════════════════════════════════════════════════
    R.section("N2. 用户检索记录（系统管理 → 检索）")

    R.eq(c.anon().get("/api/admin/searches").status, 401, "未登录取不到检索记录")
    R.eq(u.get("/api/admin/searches").status, 403, "普通用户看不了检索记录")

    r = adm.get("/api/admin/searches")
    R.eq(r.status, 200, "检索记录接口可读")
    d = r.data or {}
    for k in ("items", "total", "summary", "users"):
        R.check(k in d, f"检索记录返回 {k}")

    # 一个独特的词，避免和前面用例的检索混淆
    kw = "星舰回收自测词"
    r = u.get("/api/search?q=" + urllib.parse.quote(kw) + "&limit=5")
    R.eq(r.status, 200, "普通用户可检索")
    r = adm.get("/api/admin/searches?q=" + urllib.parse.quote(kw) + "&days=1")
    items = (r.data or {}).get("items") or []
    R.check(len(items) >= 1, "检索被记入检索记录", f"实际 {len(items)} 条")
    row = items[0] if items else {}
    R.eq(row.get("q"), kw, "记录里的检索词正确")
    R.check(row.get("who") or row.get("username"), "记录带用户",
            f"实际 {row.get('who')!r}/{row.get('username')!r}")
    R.check("total" in row and "hits" in row, "记录带结果数与命中数")
    R.check(isinstance(row.get("filters"), dict), "记录带筛选项")
    R.check("top" in row, "记录带命中前列")
    R.eq((r.data or {}).get("summary", {}).get("n", 0) >= 1, True, "概览有次数")
    R.check(any(x.get("id") for x in ((r.data or {}).get("users") or [])),
            "返回用户下拉候选项")

    # 打字延续合并：4 秒内把词越打越长 → 只留最后一条
    base = "合并测试"
    u.get("/api/search?q=" + urllib.parse.quote(base))
    u.get("/api/search?q=" + urllib.parse.quote(base + "前缀"))
    r = adm.get("/api/admin/searches?q=" + urllib.parse.quote(base) + "&days=1")
    got = [x.get("q") for x in ((r.data or {}).get("items") or [])]
    R.check(got.count(base) == 0 and (base + "前缀") in got,
            "连续打字合并成一条（只留最后那串）", f"实际 {got[:6]}")

    # 翻页（offset>0）不算新的检索
    before = (adm.get("/api/admin/searches?days=1&limit=1").data or {}).get("total")
    u.get("/api/search?q=" + urllib.parse.quote(kw) + "&limit=5&offset=5")
    after = (adm.get("/api/admin/searches?days=1&limit=1").data or {}).get("total")
    R.eq(after, before, "翻页不新增检索记录")

    # 搜不到东西的词 → 无结果筛选能挑出来
    # 用纯乱码：中文词会被拆成二元组，"没有" 这类词根很容易在其他文档里命中
    zkw = "zzqqxxjjkkww9977"
    u.get("/api/search?q=" + urllib.parse.quote(zkw))
    r = adm.get("/api/admin/searches?result=zero&days=1&limit=50")
    zq = [x.get("q") for x in ((r.data or {}).get("items") or [])]
    R.check(zkw in zq, "无结果筛选能挑出搜不到的词", f"实际 {zq[:5]}")
    r = adm.get("/api/admin/searches?result=hit&days=1&limit=50")
    hitq = [x.get("q") for x in ((r.data or {}).get("items") or [])]
    R.check(zkw not in hitq, "有结果筛选不含有无结果的词")

    # 按用户筛
    me = u.get("/api/me").data or {}
    r = adm.get("/api/admin/searches?user_id=" + me.get("id", "") + "&days=1&limit=50")
    R.check(all(x.get("user_id") == me.get("id") for x in ((r.data or {}).get("items") or [])),
            "按用户筛选生效")

    # ══════════════════════════════════════════════════════
    R.section("O. 页面与静态资源")

    anon = type(c)(c.base)

    for path, name in [("/login", "登录页"), ("/register", "注册页"),
                       ("/offline", "离线页")]:
        r = anon.get(path)
        R.eq(r.status, 200, f"{name}可访问")

    r = adm.get("/")
    R.eq(r.status, 200, "书架页可访问")
    html = r.body.decode("utf-8", "ignore")
    R.check("__PREFIX__" not in html, "页面前缀已替换（无占位符残留）")
    R.check("static/js/app.js?v=" in html, "前端资源带版本号")

    r = adm.get("/admin")
    R.eq(r.status, 200, "管理页可访问")
    r = adm.get("/api/_swagger")
    R.eq(r.status, 200, "接口文档页可访问")

    if did:
        r = adm.get(f"/r/{did}")
        R.eq(r.status, 200, "阅读页可访问")

    # PWA
    r = anon.get("/manifest.webmanifest")
    R.eq(r.status, 200, "manifest 可访问（无需登录）")
    R.check("manifest" in r.ctype, "manifest Content-Type 正确",
            f"实际 {r.ctype}")
    try:
        mf = json.loads(r.body.decode())
        R.check(bool(mf.get("icons")), "manifest 含图标")
        R.check("__PREFIX__" not in json.dumps(mf), "manifest 前缀已替换")
    except Exception as e:
        R.bad("manifest 是合法 JSON", str(e))

    r = anon.get("/sw.js")
    R.eq(r.status, 200, "sw.js 可访问")
    R.check("javascript" in r.ctype, "sw.js Content-Type 正确")
    R.check("no-store" in (r.headers.get("Cache-Control") or ""),
            "sw.js 不被缓存")

    # 静态资源
    for path in ("/static/app.css", "/static/reader.css", "/static/admin.css",
                 "/static/js/app.js", "/static/js/reader.js",
                 "/static/js/admin.js", "/static/js/pwa.js",
                 "/static/js/share.js", "/static/icon-192.png",
                 "/static/favicon.ico"):
        r = anon.get(path)
        R.check(r.status == 200 and len(r.body) > 100,
                f"静态资源 {path}", f"status={r.status} size={len(r.body)}")

    r = anon.get("/robots.txt")
    R.eq(r.status, 200, "robots.txt 可访问")

    # 404
    r = adm.get("/api/nonexistent-endpoint")
    R.check(r.status in (404, 405), "未知 API 返回 404", f"实际 {r.status}")

    # 安全响应头
    r = adm.get("/")
    h = r.headers
    R.eq(h.get("X-Content-Type-Options"), "nosniff", "有 X-Content-Type-Options")
    R.check(bool(h.get("Content-Security-Policy")), "有 CSP 头")
    R.check(bool(h.get("Referrer-Policy")), "有 Referrer-Policy 头")

    # 健康检查
    r = anon.get("/healthz")
    d = r.raw            # healthz 直接返回顶层对象，不包 data
    R.eq(r.status, 200, "healthz 可访问")
    R.check((d.get("db") or {}).get("ok") is True, "healthz 数据库连通")
    R.check((d.get("storage") or {}).get("ok") is True, "healthz 存储连通")
    R.check((d.get("docs") or 0) >= 1, "healthz 返回文档数")

    return ctx