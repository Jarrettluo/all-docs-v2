"""用户检索记录：谁在什么时候搜了什么、搜出来多少。

和 agent_calls 的区别
--------------------
`agent_calls` 记的是机器（智能体令牌）调接口；
这里记的是**人在检索框里输入的内容** —— 系统管理页拿它回答
「大家最近在找什么」「哪些词搜不出东西」（后者说明库里缺内容，或者用户不会搜）。

几条写入规则（都是为了别把表灌成噪音）
--------------------------------------
* **只在 q 非空时记**：空检索（只是点筛选、翻页）不是「检索」。
* **打字延续合并**：同一用户 4 秒内把词越打越长（或按退格越打越短）且筛选没变
  → 覆盖上一条。否则打「量子通信」会留下 量子 / 量子通 / 量子通信 三条碎片。
* **连续点筛选合并**：2.5 秒内同一个词只是换了筛选 → 覆盖上一条的筛选与结果。
* **重复搜同一串**：30 秒内同样的词同样的筛选 → 不新增，只把 repeats+1 并刷新时间。

写失败静默：记日志不能影响检索本身。
"""
from __future__ import annotations

import json
import time

from . import db, geoip, timeutil


def _filters_json(filters: dict | None) -> str:
    """只留真正设了值的筛选项，键排序后存（方便做「筛选是否变化」的比较）。"""
    f = {k: v for k, v in (filters or {}).items() if v not in ("", None, 0, False)}
    return json.dumps(f, ensure_ascii=False, sort_keys=True)


def log(*, user_row: dict | None = None, user_id: str = "", username: str = "",
        q: str = "", filters: dict | None = None, total: int = 0, hits: int = 0,
        top: list | None = None, ms: int = 0, ip: str = "") -> None:
    try:
        q = (q or "").strip()
        if not q:
            return
        uid = (user_id or (user_row or {}).get("id") or "")[:64]
        uname = (username or (user_row or {}).get("username") or "")[:64]
        fj = _filters_json(filters)
        tp = json.dumps(top or [], ensure_ascii=False)

        last = db.q1(
            "SELECT id, q, filters, created_at, repeats FROM search_logs "
            "WHERE user_id=? ORDER BY created_at DESC LIMIT 1", (uid,))
        age = None
        if last and last.get("created_at") is not None:
            try:
                age = time.time() - last["created_at"].timestamp()
            except Exception:
                age = None

        if last and age is not None:
            lq = last.get("q") or ""
            lf = last.get("filters") or "{}"
            # 打字延续：前缀关系 + 筛选没变 → 覆盖上一条（次数不 +1）
            if age < 4 and lq and (q.startswith(lq) or lq.startswith(q)) and fj == lf:
                db.ex(
                    "UPDATE search_logs SET q=?, total=?, hits=?, top=?, ms=? WHERE id=?",
                    (q[:300], int(total or 0), int(hits or 0), tp, int(ms or 0), last["id"]))
                return
            # 连续点筛选：同一个词、筛选变了 → 覆盖上一条
            if age < 2.5 and lq == q:
                db.ex(
                    "UPDATE search_logs SET filters=?, total=?, hits=?, top=?, ms=? WHERE id=?",
                    (fj, int(total or 0), int(hits or 0), tp, int(ms or 0), last["id"]))
                return
            # 同一串再搜一次：合并成一条，只记次数与最新时间
            if age < 30 and lq == q and lf == fj:
                db.ex(
                    "UPDATE search_logs SET repeats=COALESCE(repeats,1)+1, total=?, hits=?, "
                    "top=?, ms=?, created_at=now() WHERE id=?",
                    (int(total or 0), int(hits or 0), tp, int(ms or 0), last["id"]))
                return

        db.ex(
            "INSERT INTO search_logs(id,user_id,username,q,filters,total,hits,top,ms,ip,"
            "ip_region,repeats,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,1,now())",
            (db.new_id(), uid, uname, q[:300], fj, int(total or 0), int(hits or 0),
             tp, int(ms or 0), (ip or "")[:64], geoip.label(ip)[:64]))
    except Exception:
        pass


def _decode(row: dict) -> dict:
    d = dict(row)
    d["created_at"] = timeutil.fmt_ts(d.get("created_at"))
    d["who"] = d.get("nickname") or d.get("username") or ""
    try:
        d["filters"] = json.loads(d.get("filters") or "{}")
    except Exception:
        d["filters"] = {}
    try:
        d["top"] = json.loads(d.get("top") or "[]")
    except Exception:
        d["top"] = []
    d.pop("nickname", None)
    return d


def query(*, q: str = "", user_id: str = "", days: int = 0, result: str = "",
          limit: int = 50, offset: int = 0) -> dict:
    """检索记录列表。

    q 在「检索词 / 用户名」里模糊匹配；result = zero / hit 只看无结果 / 有结果。
    返回 summary（同时间窗下的总次数、人数、无结果次数、高频词）和 users
    （下拉筛选用，只列真搜过的人）。
    """
    where, args = [], []
    if q:
        where.append("(s.q ILIKE %s OR s.username ILIKE %s)")
        like = f"%{q}%"
        args.extend([like, like])
    if user_id:
        where.append("s.user_id=%s")
        args.append(user_id)
    if days and days > 0:
        where.append("s.created_at > now() - interval '%d days'" % int(days))
    if result == "zero":
        where.append("COALESCE(s.total,0)=0")
    elif result == "hit":
        where.append("COALESCE(s.total,0)>0")

    cond = (" WHERE " + " AND ".join(where)) if where else ""
    total = db.q1("SELECT COUNT(*) c FROM search_logs s" + cond, args) or {"c": 0}
    rows = db.q(
        "SELECT s.*, u.nickname FROM search_logs s LEFT JOIN users u ON u.id=s.user_id"
        + cond + " ORDER BY s.created_at DESC LIMIT %s OFFSET %s",
        args + [limit, offset])

    scond = ""
    if days and days > 0:
        scond = " WHERE created_at > now() - interval '%d days'" % int(days)
    s1 = db.q1(
        "SELECT COUNT(*) n, COUNT(DISTINCT user_id) u, "
        "COUNT(*) FILTER (WHERE COALESCE(total,0)=0) z FROM search_logs" + scond) or {}
    topq = db.q("SELECT q, COUNT(*) c FROM search_logs" + scond +
                " GROUP BY q ORDER BY c DESC, q LIMIT 8")
    users = db.q(
        "SELECT s.user_id id, COALESCE(u.nickname,'') nick, MAX(s.username) uname, "
        "COUNT(*) c FROM search_logs s LEFT JOIN users u ON u.id=s.user_id "
        "GROUP BY s.user_id, u.nickname ORDER BY c DESC LIMIT 100")

    return {
        "items": [_decode(r) for r in rows],
        "total": int(total["c"]),
        "limit": limit,
        "offset": offset,
        "summary": {"n": int(s1.get("n") or 0), "users": int(s1.get("u") or 0),
                    "zero": int(s1.get("z") or 0),
                    "top": [{"q": r["q"], "count": int(r["c"])} for r in topq]},
        "users": [{"id": r["id"] or "", "name": r.get("nick") or r.get("uname") or "",
                   "count": int(r["c"])} for r in users if r.get("id")],
    }


def purge(days: int = 180) -> int:
    """清理超过保留期的检索记录。"""
    n = int(days or 0)
    if n <= 0:
        n = 180
    r = db.q1("SELECT COUNT(*) c FROM search_logs "
              "WHERE created_at < now() - interval '%d days'" % n) or {"c": 0}
    db.ex("DELETE FROM search_logs WHERE created_at < now() - interval '%d days'" % n)
    return int(r["c"]) if r else 0
