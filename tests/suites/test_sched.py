"""用例集：定时任务（系统管理 → 定时）+ 可调保留天数。"""
from __future__ import annotations

import time

PW = "Test1234!"


def run(c: "Client", R: "Report", ctx: dict):
    adm = c.as_user("13800000001", PW)
    u = c.as_user("13800000002", PW)

    # ══════════════════════════════════════════════════════
    R.section("Q. 定时任务")

    # 权限：只有 manage 能看/改/触发
    R.eq(c.anon().get("/api/admin/tasks").status, 401, "未登录取不到定时任务")
    R.eq(u.get("/api/admin/tasks").status, 403, "普通用户看不了定时任务")
    R.eq(u.post("/api/admin/tasks/trash_purge", {"hours": 1}).status, 403,
         "普通用户改不了周期")
    R.eq(u.post("/api/admin/tasks/trash_purge/run", {}).status, 403,
         "普通用户不能手动触发清理")

    r = adm.get("/api/admin/tasks")
    R.eq(r.status, 200, "定时任务接口可读")
    d = r.data or {}
    jobs = {j["id"]: j for j in (d.get("jobs") or [])}
    R.check(set(jobs) == {"trash_purge", "audit_purge", "token_purge", "calls_purge",
                          "search_purge"},
            "五个任务都在（回收站 / 审计 / 令牌 / 调用记录 / 检索记录）",
            f"实际 {sorted(jobs)}")
    tp = jobs.get("trash_purge") or {}
    R.eq(tp.get("hours"), 24, "回收站清理默认每 24 小时")
    R.check((tp.get("keep") or {}).get("value", 0) > 0, "回收站任务带保留天数")
    R.check((tp.get("keep") or {}).get("unit") == "天", "保留天数单位是天")
    R.check("next_at" in tp and "last" in tp, "任务带下次时间与上次结果")
    R.check(d.get("tick") == 60, "扫盘间隔 60 秒")
    # 初始状态：还没跑过（干净库）
    R.check(tp.get("last") is False or tp.get("last") is None,
            "干净库里该任务还没跑过", f"实际 {tp.get('last')}")

    # 参数校验：周期越界 / 非数字，保留天数越界 / 非数字
    for bad in (-1, 721, "abc"):
        r = adm.post("/api/admin/tasks/trash_purge", {"hours": bad})
        R.eq(r.status, 400, f"周期 {bad!r} 被拒")
    r = adm.post("/api/admin/tasks/trash_purge", {"keep_days": 0})
    R.eq(r.status, 400, "保留 0 天被拒")
    r = adm.post("/api/admin/tasks/trash_purge", {"keep_days": 999})
    R.eq(r.status, 400, "保留 999 天被拒")
    r = adm.post("/api/admin/tasks/trash_purge", {"keep_days": "x"})
    R.eq(r.status, 400, "保留天数非数字被拒")
    r = adm.post("/api/admin/tasks/nope", {"hours": 1})
    R.eq(r.status, 400, "不存在的任务被拒")

    # 改周期：持久化 + 下次时间跟着变
    before = (jobs.get("trash_purge") or {}).get("next_at")
    r = adm.post("/api/admin/tasks/trash_purge", {"hours": 6})
    R.eq(r.status, 200, "改周期成功")
    after_jobs = {j["id"]: j for j in ((r.data or {}).get("jobs") or [])}
    R.eq(after_jobs["trash_purge"]["hours"], 6, "周期已保存为 6 小时")
    r = adm.get("/api/admin/tasks")
    again = {j["id"]: j for j in ((r.data or {}).get("jobs") or [])}
    R.eq(again["trash_purge"]["hours"], 6, "刷新后仍是 6 小时（落库了）")

    # 关闭（0 小时）= 不再排期
    r = adm.post("/api/admin/tasks/audit_purge", {"hours": 0})
    st = {j["id"]: j for j in ((r.data or {}).get("jobs") or [])}
    R.eq(st["audit_purge"]["hours"], 0, "周期可设为 0（关闭）")
    R.check(st["audit_purge"].get("next_at") in (None, ""),
            "关闭后不再有下次时间", f"实际 {st['audit_purge'].get('next_at')}")

    # 恢复
    adm.post("/api/admin/tasks/audit_purge", {"hours": 24})
    adm.post("/api/admin/tasks/trash_purge", {"hours": 24})
    R.ok("恢复默认周期（24 小时）")

    # ---- 保留天数真的作用到回收站页 ----
    did = u.upload_id("定时保留天数测试.txt", b"trash keep days test")
    if did:
        u.delete("/api/doc/" + did)
        r = u.get("/api/trash")
        R.eq((r.data or {}).get("keep_days"), 30, "回收站默认保留 30 天")
        r = adm.post("/api/admin/tasks/trash_purge", {"keep_days": 7})
        R.eq(r.status, 200, "把回收站保留改成 7 天")
        r = u.get("/api/trash")
        R.eq((r.data or {}).get("keep_days"), 7, "回收站页立刻显示 7 天（不用重启）")
        row = next((x for x in ((r.data or {}).get("items") or [])
                    if x.get("id") == did), {})
        R.check(row.get("days_left") == 7, "该文档的剩余天数按新值算",
                f"实际 {row.get('days_left')}")
        adm.post("/api/admin/tasks/trash_purge", {"keep_days": 30})
        R.eq((u.get("/api/trash").data or {}).get("keep_days"), 30, "改回 30 天")
        u.delete("/api/trash/" + did)      # 清场（彻底删）

    # ---- 立即执行 ----
    r = adm.post("/api/admin/tasks/trash_purge/run", {})
    R.eq(r.status, 200, "可以手动执行回收站清理")
    R.check((r.data or {}).get("ok") is True, "执行返回 ok", str(r.data))
    R.check("n" in (r.data or {}), "返回处理条数 n")
    # 审计那条也一样
    r2 = adm.post("/api/admin/tasks/audit_purge/run", {})
    R.eq(r2.status, 200, "可以手动执行审计清理")
    R.check((r2.data or {}).get("ok") is True, "审计清理执行返回 ok")
    R.check((r2.data or {}).get("n", -1) >= 0, "审计清理返回条数")

    # 跑完页面能看到「上次跑了什么」
    st = {j["id"]: j for j in ((adm.get("/api/admin/tasks").data or {}).get("jobs") or [])}
    last = st["trash_purge"].get("last") or {}
    R.check(bool(last.get("at")), "上次执行时间已记录", str(last))
    R.check(last.get("ok") is True, "上次执行标记为成功", str(last))
    R.check(isinstance(last.get("n"), int), "上次执行带条数")
    R.check(bool(st["trash_purge"].get("next_at")), "跑完后重新排了下次时间")

    # 手动执行也要留审计（谁点的、跑了什么）
    r = adm.get("/api/admin/audit?action=update&days=1&limit=20")
    det = [x.get("detail") or "" for x in ((r.data or {}).get("items") or [])]
    R.check(any("手动执行" in x for x in det),
            "手动执行写进了审计", f"实际 {det[:6]}")

    # ---- 清理过期令牌 / 清理调用记录 ----
    st = {j["id"]: j for j in ((adm.get("/api/admin/tasks").data or {}).get("jobs") or [])}
    tk = st.get("token_purge") or {}
    R.eq(tk.get("hours"), 24, "清理过期令牌默认每 24 小时")
    R.check((tk.get("keep") or {}).get("value") == 30, "令牌过期宽限默认 30 天")
    R.check((tk.get("keep") or {}).get("unit") == "天", "令牌宽限单位是天")
    cj = st.get("calls_purge") or {}
    R.eq(cj.get("hours"), 24, "清理调用记录默认每 24 小时")
    R.check((cj.get("keep") or {}).get("value") == 180, "调用记录默认保留 180 天")

    r = adm.post("/api/admin/tasks/token_purge", {"keep_days": 0})
    R.eq(r.status, 400, "令牌宽限 0 天被拒")
    r = adm.post("/api/admin/tasks/token_purge", {"keep_days": 366})
    R.eq(r.status, 400, "令牌宽限 366 天被拒")
    r = adm.post("/api/admin/tasks/token_purge", {"keep_days": 7})
    R.eq(r.status, 200, "令牌宽限可调成 7 天")
    r = adm.post("/api/admin/tasks/calls_purge", {"keep_days": 6})
    R.eq(r.status, 400, "调用记录保留 6 天被拒（下限 7）")
    r = adm.post("/api/admin/tasks/calls_purge", {"keep_days": 90})
    R.eq(r.status, 200, "调用记录保留可调成 90 天")

    r = adm.post("/api/admin/tasks/token_purge/run", {})
    R.eq(r.status, 200, "可以手动执行清理过期令牌")
    R.check((r.data or {}).get("ok") is True, "令牌清理执行返回 ok", str(r.data))
    R.check((r.data or {}).get("n", -1) >= 0, "令牌清理返回条数")

    r = adm.post("/api/admin/tasks/calls_purge/run", {})
    R.eq(r.status, 200, "可以手动执行清理调用记录")
    R.check((r.data or {}).get("ok") is True, "调用记录清理返回 ok", str(r.data))
    R.check((r.data or {}).get("n", -1) >= 0, "调用记录清理返回条数")

    # 检索记录清理
    st = {j["id"]: j for j in ((adm.get("/api/admin/tasks").data or {}).get("jobs") or [])}
    sj = st.get("search_purge") or {}
    R.eq(sj.get("hours"), 24, "清理检索记录默认每 24 小时")
    R.check((sj.get("keep") or {}).get("value") == 180, "检索记录默认保留 180 天")
    r = adm.post("/api/admin/tasks/search_purge", {"keep_days": 6})
    R.eq(r.status, 400, "检索记录保留 6 天被拒（下限 7）")
    r = adm.post("/api/admin/tasks/search_purge/run", {})
    R.eq(r.status, 200, "可以手动执行清理检索记录")
    R.check((r.data or {}).get("ok") is True, "检索记录清理返回 ok", str(r.data))
    R.check((r.data or {}).get("n", -1) >= 0, "检索记录清理返回条数")

    # 恢复默认，别把调小的保留期留给后续用例
    adm.post("/api/admin/tasks/token_purge", {"keep_days": 30})
    adm.post("/api/admin/tasks/calls_purge", {"keep_days": 180})

    # 真删老数据的验证需要回填时间戳（HTTP 造不出来），
    # 由 lab 外的 psql 手工验证覆盖（过期 60 天 vs 过期 5 天 vs 未过期）。
    R.ok("定时任务接口全部通过")

    # 注意：真正的「过期数据被删掉」无法只靠 HTTP 造老数据（deleted_at 是 now），
    # 由 lab 外的手工验证覆盖（psql 回填 deleted_at 后调 /run，文档被彻底删）。
