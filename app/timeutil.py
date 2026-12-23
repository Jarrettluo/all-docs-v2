"""时间处理：所有对外显示的时间都经过这里，避免时区错乱。

背景（2026-12-22 修的 bug）
--------------------------
`audit_logs.created_at` 等字段是 `timestamptz`，PG 会话时区是 UTC，
psycopg 取回来是带 UTC 的 datetime。如果直接 `strftime()`，
拿到的是 **UTC 钟面值**，显示出来比北京时间慢 8 小时。

修法：统一走 `fmt_ts()` / `iso_ts()`，先在应用层转成 `APP_TZ` 再格式化。
不依赖数据库会话时区 —— 换部署地只要改 `APP_TZ` 环境变量。

两类输出，别混用
----------------
`fmt_ts`  给人看：`2026-12-22 06:42:32`（本地时区，无偏移）
`iso_ts`  给程序算：`2026-12-22T06:42:32+08:00`（带偏移，前端 new Date() 能正确解析）

剩余天数、是否过期这类计算必须用 `iso_ts`，否则浏览器按本地时区解释
一个没有偏移的字符串，会再错一次。
"""
from __future__ import annotations

import os
from contextvars import ContextVar
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # Python < 3.9
    ZoneInfo = None  # type: ignore
    ZoneInfoNotFoundError = Exception  # type: ignore

_TZ_NAME = os.environ.get("APP_TZ", "Asia/Shanghai").strip() or "Asia/Shanghai"

try:
    APP_TZ = ZoneInfo(_TZ_NAME) if ZoneInfo else timezone.utc
except Exception:
    # 时区名写错时不要让整个应用崩，退回 UTC 并留个记号
    APP_TZ = timezone.utc
    _TZ_NAME = "UTC"

# 每个请求自己的时区：中间件按「登录用户设置 → X-Timezone 头 → APP_TZ」解析出来，
# 放进这个 ContextVar。所有 fmt_ts / fmt_date / iso_ts 都读它，所以不需要改
# 上百个调用点。默认值就是 APP_TZ（未设置时保持原行为）。
_REQ_TZ: ContextVar = ContextVar("request_tz", default=None)


def set_request_tz(name: str | None) -> None:
    """设置当前请求的时区（中间件调用）。非法名字忽略，退回 APP_TZ。"""
    tz = None
    nm = (name or "").strip()
    if nm and ZoneInfo is not None:
        try:
            tz = ZoneInfo(nm)
        except Exception:
            tz = None
    _REQ_TZ.set(tz)


def current_tz():
    tz = _REQ_TZ.get()
    return tz if tz is not None else APP_TZ


def valid_tz(name: str) -> bool:
    """校验时区名是否可用（供用户设置接口用）。"""
    nm = (name or "").strip()
    if not nm or ZoneInfo is None:
        return False
    try:
        ZoneInfo(nm)
        return True
    except Exception:
        return False


def _as_dt(v) -> datetime | None:
    """把各种输入统一成带时区的 datetime。

    接受 datetime / ISO 字符串 / None。
    没有时区信息的按 UTC 处理 —— 库里存的都是 timestamptz，
    拿到的字符串不带偏移只可能是人为拼的。
    """
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        dt = v
    else:
        s = str(v).strip()
        if not s:
            return None
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def to_app_tz(v):
    """转成当前请求时区的 datetime；无法解析时返回 None。"""
    dt = _as_dt(v)
    if dt is None:
        return None
    return dt.astimezone(current_tz())


def naive_from_app_tz(v):
    """把「按 APP_TZ 写的裸时间串」（docs.created_at 这类 TEXT 字段）转成当前时区。

    库里的这些字段是 db.now() 用服务器本地时间写进去的（无偏移），
    所以不能当 UTC 解析，否则会偏一个时区差。同区时原样返回，保持字符串稳定。
    """
    if v is None or v == "":
        return v
    if isinstance(v, str):
        try:
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return v
    elif isinstance(v, datetime):
        dt = v
    else:
        return v
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=APP_TZ)
    tz = current_tz()
    if dt.astimezone(tz).utcoffset() == dt.astimezone(APP_TZ).utcoffset():
        return v if isinstance(v, str) else dt.astimezone(tz)
    return dt.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S" if isinstance(v, str) and len(v) > 10 else "%Y-%m-%d")


def fmt_ts(v, default: str = "") -> str:
    """给人看的格式：`2026-12-22 06:42:32`（本地时区）。"""
    dt = to_app_tz(v)
    if dt is None:
        return default
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def fmt_date(v, default: str = "") -> str:
    """只要日期：`2026-12-22`。"""
    dt = to_app_tz(v)
    if dt is None:
        return default
    return dt.strftime("%Y-%m-%d")


def iso_ts(v) -> str | None:
    """给程序算的格式：`2026-12-22T06:42:32+08:00`。

    带偏移，前端 `new Date(...)` 解析后做差值是准确的。
    """
    dt = to_app_tz(v)
    if dt is None:
        return None
    return dt.isoformat()


def now_str() -> str:
    """当前时间（固定按 APP_TZ 存储时区），用于写 TEXT 类型的时间字段。

    注意：不能用请求时区 —— 落库的裸时间串必须永远用同一个时区，
    否则同一条记录换个人看会被再转一次。
    """
    return datetime.now(APP_TZ).strftime("%Y-%m-%d %H:%M:%S")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def is_past(v) -> bool:
    """是否已过去（用于判断过期）。"""
    dt = _as_dt(v)
    if dt is None:
        return False
    return datetime.now(timezone.utc) > dt


def days_left(v) -> int | None:
    """还剩几天（向上取整）。None = 无期限或无法解析。"""
    dt = _as_dt(v)
    if dt is None:
        return None
    delta = dt - datetime.now(timezone.utc)
    return max(0, -(-int(delta.total_seconds()) // 86400))