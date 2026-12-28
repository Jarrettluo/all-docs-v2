"""定时任务：进程内轻量调度 + 管理员可调参数。

为什么不用 crontab / systemd timer
----------------------------------
* 这里要定时的事（回收站 / 审计 / 令牌 / 调用记录清理）几乎只由**保留天数**
  决定行为。用 cron 就得把天数写死在命令行里，管理员想从 30 天改成 14 天
  还得出机器改配置 —— 那是运维动作，不是运营动作。
* 清理要用的函数（service.purge_expired / audit.purge）本来就在应用进程里，
  另起一个进程还得再装一份环境、连同一套库。
* 系统管理页要显示「上次什么时候跑的、跑了多少」—— 自己调度就能把记录入库，
  不必去 grep journal。

设计取舍
--------
* 周期与保留天数存 `app_settings`（见 settings.py），改完下一个 tick 就生效。
* 每 60 秒扫一遍 JOBS（任务量很小，没必要按 next-fire 排序建事件循环）。
* 启动后先等 90 秒再开始扫：db.init / 回填 / 遗留解析任务重排都在启动那几秒，
  别去抢连接。
* 多个 worker 时用 Postgres **会话级 advisory lock** 互斥：抢不到锁就跳过这一轮，
  保证同一个任务只有一个进程在跑（生产是 workers 1，但别指望运维永远不改）。
* 失败后 10 分钟重试，不是 60 秒 —— 真坏了（比如库被 DROP）不该每分钟左右拉一次日志。
* 每个任务只保留最近 40 条执行记录，避免 sched_runs 自己变成需要清理的表。
"""
from __future__ import annotations

import threading
import time
import traceback
from contextlib import contextmanager

from . import agent, audit, db, i18n, searchlog, service, settings, timeutil, tokens

TICK = 60            # 每 60 秒扫一次
START_DELAY = 90     # 启动后先等 90 秒（避开 db.init / 回填 / 遗留任务重排）
RETRY_DELAY = 600    # 失败后 10 分钟再试
KEEP_RUNS = 40       # 每个任务保留最近 40 条执行记录

AUDIT_KEEP_DEFAULT = 180      # 审计保留天数（和 /api/admin/audit/purge 的默认一致）
TRASH_KEEP_DEFAULT = 30       # 回收站保留天数（和 service.TRASH_KEEP_DAYS 的默认一致）
TOKEN_KEEP_DEFAULT = 30       # 令牌过期后再留几天才删
CALLS_KEEP_DEFAULT = 180      # 调用记录保留天数（和审计对齐：都是半年）
SEARCH_KEEP_DEFAULT = 180     # 检索记录保留天数（同上）

# 任务表。
#   hours_key   周期（小时，0 = 关闭）存在 app_settings 的哪个键
#   keep        保留天数参数（管理员可在同一行里改；None = 这个任务没有）
#   run()       干活，返回「处理了多少」这个整数，用来显示「删除 3 份文档」
JOBS: list[dict] = [
    {
        "id": "trash_purge",
        "label": "清理过期回收站",
        "desc": "彻底删除超过保留期的回收站文档：原件、缓存、分享一起清",
        "default_hours": 24,
        "keep": {"key": "trash_keep_days", "label": "回收站保留",
                 "default": TRASH_KEEP_DEFAULT, "min": 1, "max": 365},
        "unit": "份文档",
        "run": lambda: service.purge_expired(),
    },
    {
        "id": "audit_purge",
        "label": "清理过期审计",
        "desc": "删除超过保留期的审计记录，别让 audit_logs 无限涨",
        "default_hours": 24,
        "keep": {"key": "audit_keep_days", "label": "审计保留",
                 "default": AUDIT_KEEP_DEFAULT, "min": 7, "max": 3650},
        "unit": "条记录",
        "run": lambda: audit.purge(settings.get_int("audit_keep_days",
                                                    AUDIT_KEEP_DEFAULT)),
    },
    {
        "id": "token_purge",
        "label": "清理过期令牌",
        "desc": "删除过期超过宽限期的智能体令牌：刚过期、还在宽限期内的保留，列表里能看得到「已过期」",
        "default_hours": 24,
        "keep": {"key": "token_keep_days", "label": "过期宽限",
                 "default": TOKEN_KEEP_DEFAULT, "min": 1, "max": 365},
        "unit": "个令牌",
        "run": lambda: tokens.purge_expired(settings.get_int("token_keep_days",
                                                             TOKEN_KEEP_DEFAULT)),
    },
    {
        "id": "calls_purge",
        "label": "清理过期调用记录",
        "desc": "删除超过保留期的智能体调用记录，别让 agent_calls 无限涨",
        "default_hours": 24,
        "keep": {"key": "calls_keep_days", "label": "调用记录保留",
                 "default": CALLS_KEEP_DEFAULT, "min": 7, "max": 3650},
        "unit": "条记录",
        "run": lambda: agent.purge(settings.get_int("calls_keep_days",
                                                    CALLS_KEEP_DEFAULT)),
    },
    {
        "id": "search_purge",
        "label": "清理过期检索记录",
        "desc": "删除超过保留期的用户检索记录（系统管理 → 检索）",
        "default_hours": 24,
        "keep": {"key": "search_keep_days", "label": "检索记录保留",
                 "default": SEARCH_KEEP_DEFAULT, "min": 7, "max": 3650},
        "unit": "条记录",
        "run": lambda: searchlog.purge(settings.get_int("search_keep_days",
                                                        SEARCH_KEEP_DEFAULT)),
    },
]

_JOBS = {j["id"]: j for j in JOBS}
_next: dict[str, float] = {}
_thread: threading.Thread | None = None
_lock = threading.Lock()


def _hours_key(job: dict) -> str:
    return "sched_%s_hours" % job["id"]


def job_hours(job: dict) -> int:
    """该任务的有效周期（小时）。0 = 关闭。范围夹到 0..720（30 天）。"""
    n = settings.get_int(_hours_key(job), job["default_hours"])
    return max(0, min(n, 720))


def _last_epoch(job_id: str) -> float | None:
    """上次执行时间（epoch 秒）。用于「重启后不立刻重跑」。"""
    try:
        r = db.q1("SELECT started_at FROM sched_runs WHERE job=? "
                  "ORDER BY started_at DESC LIMIT 1", (job_id,))
    except Exception:
        return None
    if not r or not r.get("started_at"):
        return None
    try:
        return r["started_at"].timestamp()
    except Exception:
        return None


def _last_row(job_id: str) -> dict | None:
    r = db.q1("SELECT started_at, ms, ok, n, detail FROM sched_runs "
              "WHERE job=? ORDER BY started_at DESC LIMIT 1", (job_id,))
    if not r:
        return None
    return {
        "at": timeutil.fmt_ts(r.get("started_at"), ""),
        "ms": int(r.get("ms") or 0),
        "ok": bool(r.get("ok")),
        "n": int(r.get("n") or 0),
        "detail": r.get("detail") or "",
    }


def _next_at(job: dict):
    """下一次大概什么时候跑（datetime）。关闭 / 还没排上时返回 None。"""
    hours = job_hours(job)
    if hours <= 0:
        return None
    with _lock:
        nxt = _next.get(job["id"])
    if nxt is None:
        last = _last_epoch(job["id"])
        # 还没跑过：第一次 tick 排的是「启动后 + 一个周期」（不是立刻跑），
        # 所以这里估 now + hours 就是它的真实下次时间 —— 之前返回 None，
        # 前端只能显示「已关闭」，和旁边绿色的「已启用」自相矛盾（实测被指出）。
        nxt = (last + hours * 3600) if last else (time.time() + hours * 3600)
    from datetime import datetime, timezone
    return datetime.fromtimestamp(nxt, timezone.utc)


def _prune(job_id: str) -> None:
    try:
        db.ex("DELETE FROM sched_runs WHERE job=? AND id NOT IN "
              "(SELECT id FROM sched_runs WHERE job=? ORDER BY started_at DESC LIMIT ?)",
              (job_id, job_id, KEEP_RUNS))
    except Exception:
        pass


@contextmanager
def _advisory(key: str):
    """跨进程互斥（会话级 advisory lock）。

    为什么不用进程内 threading.Lock：它只在单进程里有效；哪天有人把
    uvicorn 改成 --workers 4，四个进程会同时清理同一批回收站文档。
    advisory lock 由数据库裁决，抢不到就跳过，进程被杀连接断开自动释放。
    """
    got = False
    try:
        with db._get_pool().connection() as conn:
            row = conn.execute(
                "SELECT pg_try_advisory_lock(hashtext(%s)) AS ok",
                ("alldocs-sched:" + key,)).fetchone()
            got = bool(row and row.get("ok"))
            try:
                yield got
            finally:
                if got:
                    try:
                        conn.execute("SELECT pg_advisory_unlock(hashtext(%s))",
                                     ("alldocs-sched:" + key,))
                    except Exception:
                        pass
    except Exception:
        # 连库都连不上：当作没抢到锁，交给上层记失败
        yield False


def _run_once(job: dict, *, manual: bool = False) -> dict:
    """跑一次并落库。manual=True 是管理员点「立即执行」。

    不管手动还是到点，跑完都会把下一次往后推一个周期（见函数末尾）——
    否则手动清完马上又到点，看起来像「清了两遍」。
    """
    t0 = time.time()
    ok, n, detail = 1, 0, ""
    skipped = False
    try:
        with _advisory(job["id"]) as got:
            if not got:
                skipped = True
            else:
                n = int(job["run"]() or 0)
    except Exception as e:                      # noqa: BLE001 - 记下来给页面看
        ok = 0
        detail = f"{type(e).__name__}: {e}"
    ms = int((time.time() - t0) * 1000)
    if skipped:
        # 别的进程正在跑同一个任务：不写记录、不动 next（下次 tick 再说）
        return {"ok": False, "skipped": True, "n": 0, "ms": ms,
                "detail": "另一个进程正在跑"}
    try:
        db.ex("INSERT INTO sched_runs(id,job,started_at,ms,ok,n,detail) "
              "VALUES(?,?,now(),?,?,?,?)",
              (db.new_id(), job["id"], ms, ok, n, detail[:300]))
        _prune(job["id"])
    except Exception:
        pass
    hours = job_hours(job)
    if hours > 0:
        # 手动跑完也把下一次往后推：刚清完又到点重跑一遍纯属浪费，
        # 而且失败时也有重试间隔（不是每 60 秒撞一次）。
        with _lock:
            _next[job["id"]] = time.time() + (hours * 3600 if ok else RETRY_DELAY)
    return {"ok": bool(ok), "n": n, "ms": ms, "detail": detail}


def tick() -> list[dict]:
    """扫一遍所有任务，到点的跑掉。返回这一轮跑了哪些（供测试/日志）。"""
    done = []
    for job in JOBS:
        hours = job_hours(job)
        if hours <= 0:
            continue
        with _lock:
            nxt = _next.get(job["id"])
        if nxt is None:
            last = _last_epoch(job["id"])
            nxt = (last + hours * 3600) if last else (time.time() + hours * 3600)
            with _lock:
                _next[job["id"]] = nxt
        if time.time() < nxt:
            continue
        res = _run_once(job)
        done.append(dict(res, job=job["id"]))
    return done


def _loop() -> None:
    time.sleep(START_DELAY)
    while True:
        try:
            tick()
        except Exception:
            traceback.print_exc()
        time.sleep(TICK)


def start() -> None:
    """启动后台线程（幂等）。由 app startup 调用。"""
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    _thread = threading.Thread(target=_loop, name="sched", daemon=True)
    _thread.start()


# ---------------- 给系统管理页用 ----------------

def state() -> dict:
    """任务列表 + 当前参数 + 上次执行结果。"""
    jobs = []
    for j in JOBS:
        hours = job_hours(j)
        last = _last_row(j["id"])
        keep = None
        if j.get("keep"):
            k = j["keep"]
            keep = {
                "key": k["key"], "label": i18n.tr(k["label"]), "unit": "天",
                "value": settings.get_int(k["key"], k["default"]),
                "default": k["default"], "min": k["min"], "max": k["max"],
            }
        jobs.append({
            "id": j["id"],
            "label": i18n.tr(j["label"]),
            "desc": i18n.tr(j["desc"]),
            "hours": hours,
            "default_hours": j["default_hours"],
            "unit": i18n.tr(j["unit"]),
            "keep": keep,
            "last": last,
            "next_at": timeutil.iso_ts(_next_at(j)),
        })
    return {"jobs": jobs, "tick": TICK, "start_delay": START_DELAY}


def update(job_id: str, *, hours=None, keep_days=None) -> dict:
    """改周期 / 保留天数。非法值抛 ValueError（由接口翻成 400）。"""
    job = _JOBS.get(job_id)
    if not job:
        raise ValueError("没有这个定时任务")
    if hours is not None:
        try:
            h = int(hours)
        except (TypeError, ValueError):
            raise ValueError("周期要填整数小时")
        if h < 0 or h > 720:
            raise ValueError("周期范围 0–720 小时（0 = 关闭）")
        settings.set(_hours_key(job), h)
        with _lock:
            _next.pop(job_id, None)     # 改完重新算 next
    k = job.get("keep")
    if keep_days is not None and k:
        try:
            v = int(keep_days)
        except (TypeError, ValueError):
            raise ValueError("保留天数要填整数")
        if v < k["min"] or v > k["max"]:
            # 用 trf 而不是 f-string：f-string 里的 {k['min']} 会被 i18n 抽取正则
            # 当成占位符，抽出一个残句「保留天数范围 {k[」进词表（实测踩到）。
            raise ValueError(i18n.tr("保留天数范围 {min}–{max} 天").replace(
                "{min}", str(k["min"])).replace("{max}", str(k["max"])))
        settings.set(k["key"], v)
    return state()


def run_now(job_id: str) -> dict:
    """立刻跑一次（不等到期）。"""
    job = _JOBS.get(job_id)
    if not job:
        raise ValueError("没有这个定时任务")
    return _run_once(job, manual=True)
