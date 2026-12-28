"""智能体令牌：一人一 token，带有效期，可单独吊销。

为什么要改掉「一个全局 key 存在文件里」
--------------------------------------
旧做法（`data/agent_key.txt`）有三个问题：
  1. 谁拿到都能用，无法识别是谁在调
  2. 没有有效期，泄露了就是永久后门
  3. 无法单独吊销某个人，只能全站换 key

现在改成：
  · 按用户签发，一人可有多个（便于区分「我的笔记本 agent」「公司服务器 agent」）
  · 带过期时间，默认 90 天，可指定 1–3650 天，也可设永久
  · 库里只存 sha256，明文只在创建时返回一次
  · 每次调用更新 last_used 与 use_count，能在管理页看到「这个 token 多久没用过」

令牌格式：`ad_` + 32 字节 urlsafe
前缀 `ad_` 是为了能被 GitHub secret scanning 之类的工具识别出是令牌。

校验时要遍历所有启用且未过期的 token 做哈希比对吗？不 ——
直接按 sha256 精确查库（token_hash 有唯一索引），一次索引查询搞定。
所以哈希必须是**确定性**的（不加盐），这也是 token 与口令的区别：
token 是 256 位随机串，暴力破解不可行，不需要慢哈希。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from . import db, timeutil

PREFIX = "ad_"
DEFAULT_DAYS = 90
MAX_DAYS = 3650


def _hash(token: str) -> str:
    """令牌用确定性 sha256：便于按哈希直接索引查询。

    与用户口令不同 —— 口令短且人可猜，必须慢哈希 + 加盐；
    token 是 256 位随机串，不存在字典攻击，加盐反而让查询变慢。
    """
    return hashlib.sha256((token or "").encode()).hexdigest()


def _new_token() -> str:
    return PREFIX + secrets.token_urlsafe(32)


# ---------------- 默认令牌（派生，随提示词一起复制） ----------------
#
# 为什么不直接存明文：库里存明文等于把所有用户的凭据集中放在一张表里，
# 一旦库被读到就全线失守。改成「派生」——
#     token = "ad_" + base64url(HMAC-SHA256(SESSION_SECRET, "{user_id}:{ver}"))
# 好处：
#   · 明文不入库（表里仍只存 sha256），但服务端随时能重新算出来写进提示词
#   · 吊销 = 把 users.agent_key_ver +1，旧令牌再也派生不出来，立即失效
#   · 每个用户天然只有自己的令牌，不会串号
# 代价：SESSION_SECRET 一换，所有派生令牌一起失效（需要重新复制提示词）。
# 这个代价可以接受 —— 换密钥本来就应该让旧凭据作废。

DEFAULT_TOKEN_NAME = "默认令牌（随提示词复制）"


def _derive(user_id: str, ver: int) -> str:
    from . import auth
    msg = f"{user_id}:{int(ver or 0)}".encode()
    mac = hmac.new(auth.secret().encode(), msg, hashlib.sha256).digest()
    body = base64.urlsafe_b64encode(mac).decode().rstrip("=")[:43]
    return PREFIX + body


def default_token(user_id: str, *, days: int = DEFAULT_DAYS) -> dict:
    """拿到（必要时创建/续期）该用户的默认令牌，返回明文。

    这个令牌不需要用户手动点「生成」——点开「接入 AI」或复制提示词时自动就绪，
    跟着提示词一起被复制走，智能体拿到就能用。

    续期策略：有效期过了就顺延一个新的 90 天（令牌串本身不变），
    这样用户不会遇到「昨天还好好的、今天突然 401」。
    想彻底作废旧令牌 → 调 rotate_default()。
    """
    row = db.q1("SELECT id, agent_key_ver, enabled FROM users WHERE id=?", (user_id,))
    if not row:
        return {}
    if not row.get("enabled", 1):
        # 账号停用了就别再发令牌
        return {}

    ver = int(row.get("agent_key_ver") or 0)
    token = _derive(user_id, ver)
    th = _hash(token)
    expires = datetime.now(timezone.utc) + timedelta(days=int(days or DEFAULT_DAYS))

    ex = db.q1("SELECT * FROM agent_tokens WHERE token_hash=?", (th,))
    if ex:
        need_renew = False
        exp = ex.get("expires_at")
        if exp is not None:
            e = exp
            if isinstance(e, str):
                try:
                    e = datetime.fromisoformat(e.replace("Z", "+00:00"))
                except ValueError:
                    e = None
            if e is not None:
                if e.tzinfo is None:
                    e = e.replace(tzinfo=timezone.utc)
                need_renew = datetime.now(timezone.utc) > e
        # 默认令牌始终可用（它的「吊销」入口是 rotate_default），
        # 所以这里顺手把 enabled 拉回 1，避免提示词里塞一个用不了的令牌
        db.ex("UPDATE agent_tokens SET expires_at=?, enabled=1, name=? WHERE id=?",
              (expires if need_renew or exp is None else exp, DEFAULT_TOKEN_NAME, ex["id"]))
        expires_out = expires if (need_renew or exp is None) else exp
    else:
        tid = db.new_id()
        db.ex(
            "INSERT INTO agent_tokens(id,user_id,name,token_hash,expires_at,enabled,created_at)"
            " VALUES(?,?,?,?,?,1,now())",
            (tid, user_id, DEFAULT_TOKEN_NAME, th, expires))
        expires_out = expires

    return {
        "token": token,
        "expires_at": timeutil.iso_ts(expires_out),
        "days": int(days or DEFAULT_DAYS),
        "permanent": expires_out is None,
        "default": True,
    }


def rotate_default(user_id: str) -> bool:
    """重置默认令牌：版本号 +1，旧令牌立即失效，下次取提示词会得到新的。"""
    row = db.q1("SELECT agent_key_ver FROM users WHERE id=?", (user_id,))
    if not row:
        return False
    old_ver = int(row.get("agent_key_ver") or 0)
    # 先删掉旧派生令牌的记录，避免表里留一条永远匹配不上的死记录
    try:
        db.ex("DELETE FROM agent_tokens WHERE token_hash=?",
              (_hash(_derive(user_id, old_ver)),))
    except Exception:
        pass
    db.ex("UPDATE users SET agent_key_ver=? WHERE id=?", (old_ver + 1, user_id))
    return True


def _fmt(v) -> str:
    """timestamptz → 本地时间字符串（见 app/timeutil.py）。"""
    return timeutil.fmt_ts(v)


def create(user_id: str, *, name: str = "", days: int = DEFAULT_DAYS) -> dict:
    """签发一个令牌。返回里带明文 `token`，**只此一次**。"""
    # 注意：days=0 表示「永久」，不能用 `days or DEFAULT_DAYS` ——
    # 0 是假值，会被吞成 90 天，永久令牌就永远签不出来（踩过）。
    if days is None or days == "":
        days = DEFAULT_DAYS
    else:
        days = int(days)
    if days < 0:
        days = DEFAULT_DAYS
    if days > MAX_DAYS:
        days = MAX_DAYS
    expires = None
    if days > 0:
        expires = datetime.now(timezone.utc) + timedelta(days=days)

    tid = db.new_id()
    token = _new_token()
    db.ex(
        "INSERT INTO agent_tokens(id,user_id,name,token_hash,expires_at,enabled,created_at)"
        " VALUES(?,?,?,?,?,1,now())",
        (tid, user_id, (name or "")[:60], _hash(token), expires),
    )
    return {
        "id": tid,
        "token": token,          # 只在这里出现一次
        "name": name,
        "expires_at": timeutil.iso_ts(expires),
        "days": days,
        "permanent": expires is None,
    }


def resolve(token: str) -> dict | None:
    """校验令牌，返回 {token_id, user_id, ...}；无效/过期/停用返回 None。"""
    tok = (token or "").strip()
    if not tok:
        return None
    row = db.q1(
        "SELECT t.*, u.username, u.nickname, u.role, u.perms, u.enabled AS user_enabled "
        "FROM agent_tokens t LEFT JOIN users u ON u.id=t.user_id "
        "WHERE t.token_hash=?", (_hash(tok),))
    if not row:
        return None
    r = dict(row)
    if not r.get("enabled"):
        return None
    if not r.get("user_enabled", 1):
        return None
    exp = r.get("expires_at")
    if exp is not None:
        if isinstance(exp, str):
            try:
                exp = datetime.fromisoformat(exp.replace("Z", "+00:00"))
            except ValueError:
                exp = None
        if exp is not None:
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) > exp:
                return None
    return r


def touch(token_id: str) -> None:
    """记录一次使用。失败静默（不影响请求）。"""
    try:
        db.ex("UPDATE agent_tokens SET last_used=now(), use_count=COALESCE(use_count,0)+1 "
              "WHERE id=?", (token_id,))
    except Exception:
        pass


def list_for_user(user_id: str = "") -> list[dict]:
    """列令牌。user_id 为空 = 全部（管理员视角）。"""
    if user_id:
        rows = db.q("SELECT t.*, u.username, u.nickname FROM agent_tokens t "
                    "LEFT JOIN users u ON u.id=t.user_id "
                    "WHERE t.user_id=? ORDER BY t.created_at DESC", (user_id,))
    else:
        rows = db.q("SELECT t.*, u.username, u.nickname FROM agent_tokens t "
                    "LEFT JOIN users u ON u.id=t.user_id "
                    "ORDER BY t.created_at DESC")
    out = []
    for r in rows:
        d = dict(r)
        d.pop("token_hash", None)
        # 显示用：本地时区字符串
        d["created_at"] = timeutil.fmt_ts(d.get("created_at"))
        d["last_used"] = timeutil.fmt_ts(d.get("last_used"))
        # expires_at 给前端算剩余天数，必须是带偏移的 ISO。
        # 不能给 "2026-03-21 22:36:32" 这种带空格的格式 —— Safari 的
        # new Date() 解析不了，会得到 Invalid Date，剩余天数就变 NaN。
        d["expires_at"] = timeutil.iso_ts(r.get("expires_at"))
        d["expires_at_text"] = timeutil.fmt_ts(r.get("expires_at"))
        d["days_left"] = timeutil.days_left(r.get("expires_at"))
        d["expired"] = timeutil.is_past(r.get("expires_at"))
        d["permanent"] = r.get("expires_at") is None
        d["enabled"] = bool(d.get("enabled", 1))
        # 标出「默认令牌」：它是随提示词自动派生的，不是用户手动签发的。
        # 这类令牌的「停用/吊销」按钮是假的 —— default_token() 每次都会
        # 把 enabled 拉回 1，吊销后下次取提示词又用同一个派生值重建。
        # 前端据此换成「重置」按钮（对应 rotate_default，真的有效）。
        d["is_default"] = (d.get("name") or "") == DEFAULT_TOKEN_NAME
        out.append(d)
    return out


def revoke(token_id: str, user_id: str = "") -> bool:
    """吊销。带 user_id 时限制只能吊销自己的（非管理员场景）。"""
    if user_id:
        row = db.q1("SELECT 1 FROM agent_tokens WHERE id=? AND user_id=?", (token_id, user_id))
    else:
        row = db.q1("SELECT 1 FROM agent_tokens WHERE id=?", (token_id,))
    if not row:
        return False
    db.ex("DELETE FROM agent_tokens WHERE id=?", (token_id,))
    return True


def set_enabled(token_id: str, enabled: bool) -> bool:
    if not db.q1("SELECT 1 FROM agent_tokens WHERE id=?", (token_id,)):
        return False
    db.ex("UPDATE agent_tokens SET enabled=? WHERE id=?", (1 if enabled else 0, token_id))
    return True


def purge_expired(days: int = 30) -> int:
    """清理「已过期超过 days 天」的令牌（避免表无限增长）。

    为什么要宽限期而不是一见过期就删：
    过期后立刻删，用户只看到「我的令牌不见了」，不知道为什么；
    留着一段时间，令牌页会显示「已过期」，用户才知道要重新签发。
    而且默认令牌是派生的 —— 删了行不重要，下次取提示词会重建；
    手动签发的令牌删了就真没了（明文只出现过一次），所以更要留足宽限。

    days 由系统管理 → 定时的「清理过期令牌」任务传进来（可在页面上改）。
    """
    n = int(days or 0)
    if n <= 0:
        n = 30
    r = db.q1("SELECT COUNT(*) c FROM agent_tokens WHERE expires_at IS NOT NULL "
              "AND expires_at < now() - interval '%d days'" % n)
    db.ex("DELETE FROM agent_tokens WHERE expires_at IS NOT NULL "
          "AND expires_at < now() - interval '%d days'" % n)
    return int(r["c"]) if r else 0