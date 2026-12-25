"""站点设置：管理员可在网页上改的少量运行参数。

为什么单独一张表而不是放 .env
------------------------------
.env 要改文件 + 重启进程，是运维动作；而「回收站留几天」「审计留多久」
「定时任务多久跑一次」这类是**运营参数** —— 管理员在系统管理页点两下就该生效，
不该来找我改配置。所以放库里的 app_settings 表，改完下一个 tick 就生效。

取值优先级：app_settings > 环境变量默认 > 代码默认。

缓存
----
`trash_list()` 每翻一页就要读一次保留天数，每请求查库没必要。
这里带一个 10 秒的短缓存：够挡住翻页/刷新的重复读，又不至于「改了设置
半分钟才生效」让人以为没保存成功。写入时直接清缓存（同进程立即生效）。
"""
from __future__ import annotations

import threading
import time

from . import db

_TTL = 10.0
_cache: dict[str, tuple[float, str]] = {}
_lock = threading.Lock()


def _load(key: str) -> str:
    try:
        row = db.q1("SELECT value FROM app_settings WHERE key=?", (key,))
    except Exception:
        return ""
    return str((row or {}).get("value") or "")


def get(key: str, default: str = "") -> str:
    """读一个设置；没有就返回 default（不会把空串当成「设置了空值」）。"""
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _TTL:
            return hit[1] or default
    val = _load(key)
    with _lock:
        _cache[key] = (now, val)
    return val or default


def get_int(key: str, default: int) -> int:
    raw = get(key, "")
    if raw == "":
        return default
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return default


def set(key: str, value) -> None:
    """写设置（UPSERT）。value 传 None/空串表示删掉这条，回落到默认值。"""
    s = "" if value is None else str(value)
    if s == "":
        db.ex("DELETE FROM app_settings WHERE key=?", (key,))
    else:
        db.ex(
            "INSERT INTO app_settings(key,value,updated_at) VALUES(?,?,now()) "
            "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, "
            "updated_at=now()", (key, s))
    with _lock:
        _cache.pop(key, None)


def all() -> dict[str, str]:
    try:
        rows = db.q("SELECT key, value FROM app_settings")
    except Exception:
        return {}
    return {r["key"]: r["value"] for r in rows}
