"""请求限流：单进程滑动窗口计数器。

为什么不用 Redis：这套系统是单进程部署（`--workers 1`），
进程内计数就够用；引入 Redis 只为限流会把部署复杂度翻一倍。
真要多进程那天，把 `_hits` 换成 Redis 的 ZSET 即可，接口不用改。

为什么要有全局限流：登录失败早有限速了，但搜索、上传、分享口令校验
都没有。搜索是 CPU 密集的（jieba 分词 + 内存过滤），
一个人写个循环就能把进程打满，别人全卡住。

分档设计（不是一刀切）：
- 读接口宽（每分钟 300）—— 正常翻页、搜几次完全碰不到
- 写接口紧（每分钟 60）—— 上传一份文件算一次，批量传 50 份也够
- 敏感端点更紧（分享口令每分钟 20）—— 防暴力猜密码
"""
from __future__ import annotations

import threading
import time
from typing import Any

# 路径前缀 → (窗口秒数, 上限次数)
# 顺序有讲究：从具体到宽泛，第一个命中的生效。
_RULES: list[tuple[str, str, int, int]] = [
    # (method, 路径前缀, 窗口秒数, 上限)
    ("POST", "/api/s/", 60, 20),          # 分享口令校验：防爆破
    ("POST", "/api/login", 60, 30),       # 登录另有失败计数，这里只挡洪水
    ("POST", "/api/register", 60, 20),
    ("POST", "/api/upload", 60, 60),
    ("POST", "/api/", 60, 120),           # 其他写操作
    ("DELETE", "/api/", 60, 120),
    ("GET", "/api/", 60, 600),            # 读：正常用户每分钟几十次顶天
    ("GET", "/", 60, 900),                # 静态页面/资源
]

_hits: dict[str, list[float]] = {}
_lock = threading.Lock()
_last_gc = 0.0


def _client_key(request: Any) -> str:
    """按「用户 + IP」计数。

    只按 IP 会把 NAT 后面的整栋楼算成一个人（公司/学校很常见）；
    只按用户则挡不住未登录请求。所以登录用户用 uid，匿名用 IP。
    """
    try:
        from . import auth as _auth
        data = _auth.session_payload(request.cookies.get(_auth.COOKIE_NAME, ""))
        uid = (data or {}).get("uid") if data else ""
        if uid:
            return "u:" + str(uid)
    except Exception:
        pass
    ip = ""
    try:
        xff = request.headers.get("x-forwarded-for") or ""
        if xff:
            ip = xff.split(",")[0].strip()
        if not ip:
            ip = (request.client.host if request.client else "") or "?"
    except Exception:
        ip = "?"
    return "i:" + ip


def _rule_for(method: str, path: str) -> tuple[int, int] | None:
    m = (method or "GET").upper()
    for rm, prefix, window, limit in _RULES:
        if rm == m and path.startswith(prefix):
            return window, limit
    return None


def _gc(now: float) -> None:
    """定期清掉过期桶，防止内存随 IP 数无限涨。"""
    global _last_gc
    if now - _last_gc < 300:
        return
    _last_gc = now
    dead = [k for k, v in _hits.items() if not v or now - v[-1] > 3600]
    for k in dead:
        _hits.pop(k, None)


def check(request: Any) -> tuple[bool, int, int]:
    """返回 (是否放行, 剩余额度, 重试等待秒数)。

    调用方拿到 False 时返回 429 + Retry-After。
    """
    path = request.url.path
    # 健康检查、静态资源不挡：挡了监控会误报
    if path in ("/healthz", "/favicon.ico"):
        return True, 0, 0

    rule = _rule_for(request.method, path)
    if not rule:
        return True, 0, 0

    window, limit = rule
    now = time.time()
    key = f"{request.method}:{path.split('/')[2] if path.count('/') >= 2 else path}:{_client_key(request)}"

    with _lock:
        _gc(now)
        arr = [t for t in _hits.get(key, []) if now - t < window]
        if len(arr) >= limit:
            _hits[key] = arr
            wait = max(1, int(window - (now - arr[0])))
            return False, 0, wait
        arr.append(now)
        _hits[key] = arr
        return True, limit - len(arr), 0


def reset() -> None:
    """测试用：清空计数。"""
    with _lock:
        _hits.clear()