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

import hashlib
import secrets
import time
from datetime import datetime, timedelta, timezone

from . import db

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


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    try:
        return v.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(v)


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
        "expires_at": expires.isoformat() if expires else None,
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
    now = datetime.now(timezone.utc)
    for r in rows:
        d = dict(r)
        d.pop("token_hash", None)
        d["expires_at"] = _fmt(d.get("expires_at"))
        d["created_at"] = _fmt(d.get("created_at"))
        d["last_used"] = _fmt(d.get("last_used"))
        exp = r.get("expires_at")
        expired = False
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
                expired = now > e
        d["expired"] = expired
        d["permanent"] = exp is None
        d["enabled"] = bool(d.get("enabled", 1))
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


def purge_expired() -> int:
    """清理已过期且 30 天没动过的令牌（避免表无限增长）。"""
    r = db.q1("SELECT COUNT(*) c FROM agent_tokens WHERE expires_at IS NOT NULL "
              "AND expires_at < now() - interval '30 days'")
    db.ex("DELETE FROM agent_tokens WHERE expires_at IS NOT NULL "
          "AND expires_at < now() - interval '30 days'")
    return int(r["c"]) if r else 0