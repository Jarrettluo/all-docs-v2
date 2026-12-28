"""审计日志：谁在什么时候对什么做了什么。

和 `agent_calls` 的区别
-----------------------
`agent_calls` 记录的是**机器**调用接口（检索/读全文/下载/上传），
用来排查「某个 agent 在拿什么」；
`audit_logs` 记录的是**人**的行为（登录、打开文档、下载、删除、改属性…），
用来回答「这份文件是谁传的 / 谁下载过」。

两者都记，但不要合并：保留期和查询方式完全不同，
而且 agent 调用量远大于人的操作，混在一起会把人的记录淹没。

设计取舍
--------
- **写失败绝不影响主流程**：审计是旁路，不能让「记日志失败」把上传搞挂。
  所以 log() 内部吞掉所有异常。
- 只记必要字段，不记正文/密码等敏感内容。
- 查询按下标走：时间、用户、动作、目标 id 都有索引。
"""
from __future__ import annotations

import json
from typing import Any

from . import db, geoip, i18n, timeutil

# 动作常量：集中定义，避免各处写字符串拼错
LOGIN = "login"
LOGIN_FAIL = "login_fail"
LOGOUT = "logout"
REGISTER = "register"
UPLOAD = "upload"
DOWNLOAD = "download"
VIEW = "view"
DELETE = "delete"
UPDATE = "update"
REPARSE = "reparse"
SHARE_CREATE = "share_create"
SHARE_REVOKE = "share_revoke"
SHARE_VISIT = "share_visit"
USER_CREATE = "user_create"
USER_UPDATE = "user_update"
USER_DELETE = "user_delete"
TOKEN_CREATE = "token_create"
TOKEN_REVOKE = "token_revoke"
BULK = "bulk"

ACTION_LABEL: dict[str, str] = {
    LOGIN: "登录",
    LOGIN_FAIL: "登录失败",
    LOGOUT: "退出登录",
    REGISTER: "注册",
    UPLOAD: "上传",
    DOWNLOAD: "下载",
    VIEW: "查看",
    DELETE: "删除",
    UPDATE: "修改属性",
    REPARSE: "重新解析",
    SHARE_CREATE: "创建分享",
    SHARE_REVOKE: "撤销分享",
    SHARE_VISIT: "访问分享",
    USER_CREATE: "新建用户",
    USER_UPDATE: "修改用户",
    USER_DELETE: "删除用户",
    TOKEN_CREATE: "签发令牌",
    TOKEN_REVOKE: "吊销令牌",
    BULK: "批量操作",
}


def log(action: str, *, user_row: dict | None = None, user_id: str = "",
        username: str = "", target_type: str = "", target_id: str = "",
        target_name: str = "", ip: str = "", ua: str = "",
        detail: Any = "") -> None:
    """写一条审计。失败静默 —— 审计不能影响主流程。"""
    try:
        uid = user_id or (user_row or {}).get("id") or ""
        uname = username or (user_row or {}).get("username") or ""
        if isinstance(detail, (dict, list)):
            detail = json.dumps(detail, ensure_ascii=False)
        db.ex(
            "INSERT INTO audit_logs(id,user_id,username,action,target_type,target_id,"
            "target_name,ip,ip_region,ua,detail,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,now())",
            (db.new_id(), uid[:64], uname[:64], action[:32], target_type[:24],
             str(target_id or "")[:64], (target_name or "")[:200],
             (ip or "")[:64], geoip.label(ip)[:64],
             (ua or "")[:200], str(detail or "")[:500]),
        )
    except Exception:
        pass


def _fmt_ts(v) -> str:
    """统一走 timeutil：库里是 timestamptz（UTC），必须转成本地时区再显示。

    之前这里直接 strftime()，拿到的是 UTC 钟面值，列表上慢了 8 小时。
    """
    return timeutil.fmt_ts(v)


def query(*, action: str = "", user_id: str = "", target_id: str = "",
          q: str = "", days: int = 0, limit: int = 100, offset: int = 0,
          user: str = "", exclude_user: str = "") -> dict:
    """按条件查审计。q 会在 用户名/目标名/详情 里做模糊匹配。

    user / exclude_user 按**用户名**精确筛，不用 user_id：
    早期记录的 user_id 是空串（那时还没记 id），按 id 筛会把它们漏掉，
    而管理员在页面上认的就是用户名（手机号/邮箱）。
    """
    where, args = [], []
    if user:
        where.append("username=%s")
        args.append(user)
    if exclude_user:
        where.append("username<>%s")
        args.append(exclude_user)
    if action:
        where.append("action=%s")
        args.append(action)
    if user_id:
        where.append("user_id=%s")
        args.append(user_id)
    if target_id:
        where.append("target_id=%s")
        args.append(target_id)
    if days and days > 0:
        where.append("created_at > now() - interval '%s days'")
        # 注意：interval 不能用参数占位，用整数校验后拼接
        where[-1] = "created_at > now() - interval '%d days'" % int(days)
    if q:
        where.append("(username ILIKE %s OR target_name ILIKE %s OR detail ILIKE %s)")
        like = f"%{q}%"
        args.extend([like, like, like])

    cond = (" WHERE " + " AND ".join(where)) if where else ""
    total = db.q1("SELECT COUNT(*) c FROM audit_logs" + cond, args) or {"c": 0}
    rows = db.q(
        "SELECT * FROM audit_logs" + cond + " ORDER BY created_at DESC LIMIT %s OFFSET %s",
        args + [limit, offset])

    items = []
    for r in rows:
        d = dict(r)
        d["created_at"] = _fmt_ts(d.get("created_at"))
        d["action_label"] = i18n.tr(ACTION_LABEL.get(d.get("action") or "", d.get("action") or ""))
        items.append(d)

    # 用户分面（下拉筛选用）：只跟时间窗走，不带 action/q ——
    # 否则选了某个动作后下拉里只剩自己一个人，看着像坏了。
    uwhere = " WHERE username<>''"
    uargs: list = []
    if days and days > 0:
        uwhere += " AND created_at > now() - interval '%d days'" % int(days)
    urows = db.q("SELECT username, COUNT(*) c FROM audit_logs" + uwhere +
                 " GROUP BY username ORDER BY c DESC, username LIMIT 200", uargs)

    return {
        "items": items,
        "total": int(total["c"]),
        "limit": limit,
        "offset": offset,
        "actions": [{"key": k, "label": i18n.tr(v)} for k, v in ACTION_LABEL.items()],
        "users": [{"name": r["username"], "count": int(r["c"])} for r in urows],
    }


def stats(days: int = 7, *, user: str = "", exclude_user: str = "") -> dict:
    """审计概览：最近 N 天各动作次数 + 活跃用户。

    user / exclude_user 与 query() 同义（页面上筛了某个人之后，
    这排动作计数要跟着那个人算，否则数字对不上列表）。
    """
    cond = "WHERE created_at > now() - interval '%d days'" % int(days)
    args: list = []
    if user:
        cond += " AND username=%s"
        args.append(user)
    if exclude_user:
        cond += " AND username<>%s"
        args.append(exclude_user)
    rows = db.q("SELECT action, COUNT(*) c FROM audit_logs " + cond +
                " GROUP BY action ORDER BY c DESC", args)
    ucond = cond + " AND username<>''"
    users = db.q(
        "SELECT username, COUNT(*) c FROM audit_logs " + ucond +
        " GROUP BY username ORDER BY c DESC LIMIT 10", args)
    n_users = db.q1("SELECT COUNT(DISTINCT username) c FROM audit_logs " + ucond, args) or {"c": 0}
    return {
        "days": days,
        "users": int(n_users["c"]),
        "by_action": [{"key": r["action"], "label": i18n.tr(ACTION_LABEL.get(r["action"], r["action"])),
                       "count": r["c"]} for r in rows],
        "top_users": [{"username": r["username"], "count": r["c"]} for r in users],
    }


def for_doc(doc_id: str, limit: int = 50) -> list[dict]:
    """某份文档的全部操作记录（谁传的、谁下过、谁改过）。"""
    return query(target_id=doc_id, limit=limit)["items"]


def purge(days: int = 180) -> int:
    """清理超过 N 天的审计。默认半年，够查又不至于涨到几个 G。"""
    r = db.q1("SELECT COUNT(*) c FROM audit_logs "
              "WHERE created_at < now() - interval '%d days'" % int(days))
    db.ex("DELETE FROM audit_logs WHERE created_at < now() - interval '%d days'" % int(days))
    return int(r["c"]) if r else 0