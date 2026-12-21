"""登录鉴权：多用户 + 签名会话 Cookie。

设计取舍：
- 会话用 HMAC 签名的无状态 Cookie，不落库；密钥取 .env 的 SESSION_SECRET。
  payload 里带 uid，服务端据此取出用户与权限（改权限后立即生效，不用重登）。
- 口令用 PBKDF2-SHA256 / 210k 轮，只存哈希。
- 分享链接 /s/{token} 与 /api/s/* 保持公开：它自带 token + 可选密码 + 有效期 + 次数限制。
- 智能体接口 /api/agent/* 额外接受 Bearer key，方便 agent 长期无人值守调用。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

COOKIE_NAME = "ad_session"
SESSION_DAYS = 30

# 登录失败限速（进程内，够用；多进程部署再换 Redis）
_FAILS: dict[str, list[float]] = {}
_FAIL_WINDOW = 600      # 10 分钟
_FAIL_LIMIT = 8         # 同一 IP 10 分钟内最多 8 次失败


# ---------------- 密钥与口令 ----------------

def secret() -> str:
    s = os.environ.get("SESSION_SECRET", "").strip()
    if not s:
        raise RuntimeError("缺少 SESSION_SECRET，请写入 .env")
    return s


def hash_password(pw: str, *, iterations: int = 210_000) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256${}${}${}".format(
        iterations, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(pw: str, stored: str) -> bool:
    try:
        algo, iters, salt_b64, hash_b64 = (stored or "").split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        want = base64.b64decode(hash_b64)
        got = hashlib.pbkdf2_hmac("sha256", (pw or "").encode("utf-8"), salt, int(iters))
        return hmac.compare_digest(got, want)
    except Exception:
        return False


def password_configured() -> bool:
    return bool(os.environ.get("ADMIN_PASSWORD_HASH", "").strip())


def legacy_password_hash() -> str:
    """旧版单口令的哈希（用于首次启动时引导出第一个管理员）。"""
    return os.environ.get("ADMIN_PASSWORD_HASH", "").strip()


def check_password(pw: str) -> bool:
    stored = legacy_password_hash()
    if not stored:
        return False
    return verify_password(pw, stored)


# ---------------- 会话签名 ----------------

def _sign(payload: str) -> str:
    mac = hmac.new(secret().encode(), payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def make_session(user_id: str = "") -> str:
    """签发会话：payload = base64(json{uid, exp, v})，附 HMAC。"""
    exp = int(time.time()) + SESSION_DAYS * 86400
    payload = base64.urlsafe_b64encode(
        json.dumps({"uid": user_id or "", "exp": exp, "v": 2},
                   separators=(",", ":")).encode()
    ).decode().rstrip("=")
    return payload + "." + _sign(payload)


def session_payload(token: str) -> dict | None:
    """校验签名与有效期，返回 payload（含 uid）；无效返回 None。"""
    try:
        payload, sig = (token or "").split(".", 1)
        if not hmac.compare_digest(sig, _sign(payload)):
            return None
        raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        data = json.loads(raw)
        if int(data.get("exp") or 0) < time.time():
            return None
        return data
    except Exception:
        return None


def verify_session(token: str) -> bool:
    """仅验签与有效期。注意：这不再意味着「有权限」，权限要看用户记录。"""
    data = session_payload(token)
    return bool(data) and data.get("v") in (1, 2)


# ---------------- 登录限速 ----------------

def too_many_failures(ip: str) -> bool:
    now = time.time()
    hits = [t for t in _FAILS.get(ip, []) if now - t < _FAIL_WINDOW]
    _FAILS[ip] = hits
    return len(hits) >= _FAIL_LIMIT


def note_failure(ip: str) -> None:
    _FAILS.setdefault(ip, []).append(time.time())


def clear_failures(ip: str) -> None:
    _FAILS.pop(ip, None)


def remaining_lock(ip: str) -> int:
    """还要等多少秒才能再试（0 = 不锁）。"""
    now = time.time()
    hits = [t for t in _FAILS.get(ip, []) if now - t < _FAIL_WINDOW]
    if len(hits) < _FAIL_LIMIT:
        return 0
    return max(0, int(_FAIL_WINDOW - (now - hits[0])))