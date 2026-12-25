"""热榜：大家最近在看什么。

数据从哪来
----------
只用 `audit_logs`，不另建计数表、也不在阅读页加埋点：

  · 审计本来就在记「谁在什么时候打开了哪份文档 / 下载了哪份」
    （`/api/doc/{id}` 记 view、`/download` 记 download），一模一样的两件事
  · 另建计数表要新增写路径，漏一处（分享页、智能体接口…）就会失真；
    审计是旁路日志，天然覆盖所有入口
  · 顺带能按时间窗（1/7/30 天）切片 —— 计数表要切片就得存按天的明细

`agent_calls` 不计入：那张表记的是机器（智能体）调用，
代表不了「人正在看」。

排序
----
`readers * 4 + views + downloads * 3`：

  · 读者数权重最高 —— 一个人来回刷十次，不该把一份文档顶到榜首，
    「大家在看」的主语是**多少人**，不是多少次
  · 下载比打开更重（3 比 1）—— 下载是要落盘带走的，意愿最强
  · 最后用最近时间兜底，同分时把「刚被人看过」的排前面

空 user_id 的访问（分享链接的匿名访问）计次数但不计读者数：
算进读者会虚高（同一分钟十个人打开分享链接就是 10 个读者），
只计次数则是真实发生的浏览。
"""
from __future__ import annotations

import os
import threading
import time

from . import db, timeutil

# 允许的时间窗。接口只认这三个值 —— 别的值一律回落到 7 天，
# 免得有人传 days=36500 让整张审计表参与聚合。
WINDOWS = (1, 7, 30)
DEFAULT_DAYS = 7
MAX_LIMIT = 50

# 权重：读者 > 下载 > 浏览
W_READERS, W_VIEWS, W_DOWNLOADS = 4, 1, 3

_JOIN_ALIVE = "COALESCE(d.deleted_at,'')=''"
_JOIN_ADMIN = ("NOT EXISTS (SELECT 1 FROM families f WHERE f.id = d.family_id "
               "AND COALESCE(f.visibility,'internal')='admin_only')")


def _days(v) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return DEFAULT_DAYS
    return n if n in WINDOWS else DEFAULT_DAYS


def _limit(v) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        n = 12
    return max(1, min(n, MAX_LIMIT))


def _scope(admin: bool) -> str:
    """所有查询都要带的过滤：活着 + 普通用户看不到 admin_only 专题。"""
    sql = " AND " + _JOIN_ALIVE
    if not admin:
        sql += " AND " + _JOIN_ADMIN
    return sql


def _agg(days: int) -> str:
    """按文档聚合的子弹（多次查询共用，只换外层）。"""
    return (
        "SELECT a.target_id AS doc_id, "
        "       COUNT(*) FILTER (WHERE a.action='view') AS views, "
        "       COUNT(*) FILTER (WHERE a.action='download') AS downloads, "
        "       COUNT(DISTINCT NULLIF(a.user_id,'')) AS readers, "
        "       MAX(a.created_at) AS last_at "
        "  FROM audit_logs a "
        " WHERE a.action IN ('view','download') AND COALESCE(a.target_id,'') <> '' "
        "   AND a.created_at > now() - (%s || ' days')::interval "
        " GROUP BY a.target_id"
    )


def top_docs(days: int = DEFAULT_DAYS, limit: int = 12, *, admin: bool = False) -> list[dict]:
    """最常被看的文档。已删除 / 仅管理员专题里的文档不参与。"""
    rows = db.q(
        "SELECT t.doc_id, t.views, t.downloads, t.readers, t.last_at, "
        "       d.title, d.kind, d.ext, d.family, d.family_id, "
        "       d.page_count, d.size, d.thumb, d.excerpt "
        f"  FROM ({_agg(days)}) t "
        "  JOIN docs d ON d.id = t.doc_id "
        " WHERE 1=1" + _scope(admin) +
        f" ORDER BY (t.readers * {W_READERS} + t.views + t.downloads * {W_DOWNLOADS}) DESC, "
        "          t.last_at DESC "
        " LIMIT ?",
        (str(days), limit))

    items = []
    for r in rows:
        items.append({
            "id": r["doc_id"],
            "title": r["title"] or "",
            "display_title": db._with_ext(r["title"] or "", r.get("ext") or ""),
            "kind": r.get("kind") or "other",
            "family": r.get("family") or "",
            "family_id": r.get("family_id") or "",
            "page_count": r.get("page_count") or 0,
            "size": r.get("size") or 0,
            "thumb": r.get("thumb") or "",
            "excerpt": r.get("excerpt") or "",
            "readers": int(r.get("readers") or 0),
            "views": int(r.get("views") or 0),
            "downloads": int(r.get("downloads") or 0),
            "last_at": timeutil.fmt_ts(r.get("last_at"), ""),
        })
    return items


def top_families(days: int = DEFAULT_DAYS, limit: int = 8, *, admin: bool = False) -> list[dict]:
    """最热的专题：把该专题下所有文档的阅读量归到专题上。

    过滤条件与 top_docs 同一套 —— 否则会出现「文档榜里没有它、
    专题榜里却有」的口径不一致。
    """
    rows = db.q(
        "SELECT d.family_id AS family_id, "
        "       COUNT(DISTINCT NULLIF(a.user_id,'')) AS readers, "
        "       COUNT(*) AS views, "
        "       COUNT(DISTINCT a.target_id) AS docs, "
        "       SUM(CASE WHEN a.action='download' THEN 1 ELSE 0 END) AS downloads, "
        "       MAX(a.created_at) AS last_at "
        "  FROM audit_logs a JOIN docs d ON d.id = a.target_id "
        " WHERE a.action IN ('view','download') "
        "   AND a.created_at > now() - (%s || ' days')::interval "
        "   AND COALESCE(d.family_id,'') <> ''" + _scope(admin) +
        " GROUP BY d.family_id "
        f" ORDER BY (COUNT(DISTINCT NULLIF(a.user_id,'')) * {W_READERS} "
        f"           + COUNT(*) + SUM(CASE WHEN a.action='download' THEN 1 ELSE 0 END) * {W_DOWNLOADS}) DESC, "
        "          MAX(a.created_at) DESC "
        " LIMIT ?",
        (str(days), limit))

    out_items = []
    for r in rows:
        f = db.q1(
            "SELECT f.id, f.name, f.kind, COALESCE(f.description,'') AS description, "
            "       (SELECT COUNT(*) FROM docs x WHERE x.family_id = f.id "
            "          AND COALESCE(x.deleted_at,'')='') AS total "
            "  FROM families f WHERE f.id = ?", (r["family_id"],))
        if not f:
            continue          # 专题已删：历史审计还在，但榜单不该再挂它
        out_items.append({
            "id": f["id"],
            "name": f["name"] or "",
            "kind": f.get("kind") or "misc",
            "description": f.get("description") or "",
            "total": int(f.get("total") or 0),
            "readers": int(r.get("readers") or 0),
            "views": int(r.get("views") or 0),
            "downloads": int(r.get("downloads") or 0),
            "docs": int(r.get("docs") or 0),
            "last_at": timeutil.fmt_ts(r.get("last_at"), ""),
        })
    return out_items


def summary(days: int = DEFAULT_DAYS, *, admin: bool = False) -> dict:
    """这一段时间的总体热度：多少人看、看了多少次。"""
    r = db.q1(
        "SELECT COUNT(*) FILTER (WHERE a.action='view') AS views, "
        "       COUNT(*) FILTER (WHERE a.action='download') AS downloads, "
        "       COUNT(DISTINCT NULLIF(a.user_id,'')) AS readers "
        "  FROM audit_logs a JOIN docs d ON d.id = a.target_id "
        " WHERE a.action IN ('view','download') "
        "   AND a.created_at > now() - (%s || ' days')::interval" + _scope(admin),
        (str(days),)) or {}
    return {
        "views": int(r.get("views") or 0),
        "downloads": int(r.get("downloads") or 0),
        "readers": int(r.get("readers") or 0),
    }


# ---------------- 结果缓存 ----------------
#
# 为什么用进程内字典而不是 Redis
# ------------------------------
# · 这套服务是 uvicorn workers=1 的单进程，进程内缓存和 Redis 拿到的收益完全一样，
#   却不用多一个依赖和一个要运维的进程（项目里连 redis-py 都没装）。
# · 热榜是「看排行」：60 秒前的数据没人能察觉，但足以把连续刷新/并发点击
#   从 N 次聚合压成 1 分钟 1 次。
# · 多进程那天再说 —— 到那时把这张表换成 Redis 就行，接口形状不用变。
#
# 缓存键必须带 admin：管理员能看到 admin_only 专题下的内容，普通用户看不到，
# 两者结果不同。键里漏了它就会把管理员的榜单喂给普通用户（泄露）。
# 缓存时长（秒）。设成 0 就关掉 —— 测试实例用 0，免得「刚读了一份文档
# 立刻查热榜」读到的是上一秒的旧结果，让用例时好时坏。
_CACHE_TTL = float(os.environ.get("HOT_CACHE_TTL", "60") or 0)
_cache: dict[tuple, tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def _cache_get(key: tuple):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _CACHE_TTL:
            return hit[1]
        if hit:
            _cache.pop(key, None)
    return None


def _cache_put(key: tuple, val: dict) -> None:
    # 键空间很小（最多 3 个窗口 × 50 个 limit × 2 种身份），
    # 不会无限增长，就不做 LRU 了；顺手清一下过期的，避免长跑进程里留旧对象。
    now = time.time()
    with _cache_lock:
        for k in [k for k, v in _cache.items() if now - v[0] >= _CACHE_TTL]:
            _cache.pop(k, None)
        _cache[key] = (now, val)


def clear_cache() -> None:
    """清空热榜缓存（测试/管理用）。"""
    with _cache_lock:
        _cache.clear()


def payload(days=7, limit=12, *, admin: bool = False) -> dict:
    """热榜接口的整体返回。带 60 秒进程内缓存。"""
    d = _days(days)
    n = _limit(limit)
    key = (d, n, bool(admin))
    if _CACHE_TTL > 0:
        hit = _cache_get(key)
        if hit is not None:
            return hit
    val = {
        "days": d,
        "windows": list(WINDOWS),
        "docs": top_docs(d, n, admin=admin),
        "families": top_families(d, min(n, 10), admin=admin),
        "summary": summary(d, admin=admin),
    }
    if _CACHE_TTL > 0:
        _cache_put(key, val)
    return val
