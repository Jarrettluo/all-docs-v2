"""智能体接入：检索 / 阅读 / 下载 / 上传 + 调用记录。

鉴权模型（2026-12-22 改版）
---------------------------
**一人一令牌**，见 `app/tokens.py`：
  · 每个令牌绑定一个用户，带有效期（默认 90 天）
  · 库里只存 sha256，明文只在创建时返回一次
  · 可单独吊销 / 停用，不影响别人

为什么不再用「一个全局 key 存在文件里」：
  · 谁拿到都能用，无法追溯是谁在调
  · 没有有效期，泄露即永久后门
  · 无法单独吊销某人

调用记录
--------
每次调用都写 `agent_calls`，**带上令牌对应的 user_id**，
所以用户只能看到自己的调用记录；管理员能看到全部。

仍然保留一个「兼容 key」：环境变量 `AGENT_API_KEY` 或旧文件
`data/agent_key.txt`。这是为了让已有的自动化脚本不中断 ——
但这类调用没有用户归属，记录里 user_id 为空，且在管理页会标注为「兼容 key」。
建议尽快换成用户令牌。
"""
from __future__ import annotations

import os
import secrets
import time

from . import db, geoip, timeutil, tokens

KEY_PATH = os.environ.get("AGENT_KEY_PATH", "")


# ---------------- 兼容：旧的全局 key ----------------

def _legacy_key_path() -> str:
    if KEY_PATH:
        return KEY_PATH
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "data", "agent_key.txt")


def legacy_key() -> str:
    """读旧的全局 key；不存在则生成一个，保证老脚本继续可用。"""
    env = os.environ.get("AGENT_API_KEY", "").strip()
    if env:
        return env
    path = _legacy_key_path()
    try:
        with open(path, encoding="utf-8") as f:
            k = f.read().strip()
        if k:
            return k
    except OSError:
        pass
    k = "ad_" + secrets.token_urlsafe(24)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(k)
        os.chmod(path, 0o600)
    except OSError:
        pass
    return k


def api_key() -> str:
    """向后兼容的别名（旧代码/页面调用）。"""
    return legacy_key()


# ---------------- 鉴权 ----------------

def _extract_token(headers, query_key: str = "") -> str:
    got = (query_key or "").strip()
    if got:
        return got
    auth = (headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (headers.get("x-agent-key") or "").strip()


def authenticate(headers, query_key: str = "") -> dict | None:
    """校验令牌，返回身份信息。

    {
      "user_id": "...", "username": "...", "nickname": "...",
      "token_id": "...", "token_name": "...", "legacy": False
    }
    失败返回 None。
    """
    tok = _extract_token(headers, query_key)
    if not tok:
        return None

    # 1) 用户令牌（优先）
    r = tokens.resolve(tok)
    if r:
        tokens.touch(r["id"])
        return {
            "user_id": r.get("user_id") or "",
            "username": r.get("username") or "",
            "nickname": r.get("nickname") or "",
            "token_id": r["id"],
            "token_name": r.get("name") or "",
            "legacy": False,
        }

    # 2) 兼容全局 key：没有用户归属，只用于不让老脚本断掉
    try:
        if secrets.compare_digest(tok, legacy_key()):
            return {
                "user_id": "", "username": "兼容 key", "nickname": "",
                "token_id": "", "token_name": "legacy", "legacy": True,
            }
    except Exception:
        pass
    return None


def check_key(headers, query_key: str = "") -> bool:
    return authenticate(headers, query_key) is not None


# ---------------- 调用记录 ----------------

def log(kind: str, *, query: str = "", doc_id: str = "", results: int = 0,
        ms: int = 0, agent: str = "", ip: str = "", status: str = "ok",
        detail: str = "", user_id: str = "", token_id: str = "",
        token_name: str = "") -> None:
    """写一条调用记录。

    token_id / token_name 是「这次用的是哪个令牌」的快照。
    为什么存名字而不是外键：令牌吊销/清理后记录还得能看懂是哪个令牌调的，
    做 join 会因为令牌行被删而变成空白。
    """
    try:
        db.ex(
            "INSERT INTO agent_calls(id,kind,query,doc_id,results,ms,agent,ip,"
            "ip_region,status,detail,user_id,token_id,token_name,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (db.new_id(), kind, (query or "")[:300], doc_id, results, ms,
             (agent or "")[:80], (ip or "")[:64], geoip.label(ip)[:64],
             status, (detail or "")[:300],
             (user_id or "")[:64], (token_id or "")[:64],
             (token_name or "")[:64], db.now()))
    except Exception:
        pass


def _fmt(v) -> str:
    """timestamptz → 本地时间字符串（见 app/timeutil.py）。"""
    return timeutil.fmt_ts(v)


def recent(limit: int = 50, *, user_id: str = "") -> dict:
    """调用记录。user_id 非空时只看该用户的（管理员可以看全部）。"""
    where = " WHERE user_id=?" if user_id else ""
    args = (user_id,) if user_id else ()

    rows = db.q("SELECT c.*, u.username, u.nickname FROM agent_calls c "
                "LEFT JOIN users u ON u.id=c.user_id" + where.replace(
                    "user_id=?", "c.user_id=?") +
                " ORDER BY c.created_at DESC LIMIT ?", args + (limit,))
    stat = db.q1("SELECT COUNT(*) c FROM agent_calls" + where, args) or {"c": 0}
    today = db.q1("SELECT COUNT(*) c FROM agent_calls" + where +
                  (" AND" if where else " WHERE") + " created_at::date = CURRENT_DATE",
                  args) or {"c": 0}
    by_kind = db.q("SELECT kind, COUNT(*) c FROM agent_calls" + where +
                   " GROUP BY kind ORDER BY c DESC", args)

    calls = []
    for r in rows:
        d = dict(r)
        d["created_at"] = _fmt(d.get("created_at"))
        d["who"] = d.get("nickname") or d.get("username") or ""
        calls.append(d)
    return {
        "calls": calls,
        "total": stat["c"],
        "today": today["c"],
        "kinds": [{"key": r["kind"], "count": r["c"]} for r in by_kind],
    }


def _shape(rows: list[dict]) -> list[dict]:
    calls = []
    for r in rows:
        d = dict(r)
        d["created_at"] = _fmt(d.get("created_at"))
        d["who"] = d.get("nickname") or d.get("username") or ""
        d.pop("token_name_snapshot", None)
        calls.append(d)
    return calls


def _query_calls(conds: list[tuple[str, tuple]], *, kind: str = "", days: int = 0,
                 limit: int = 50, offset: int = 0) -> dict:
    """按条件查调用记录（内部用）。

    conds 是 [(条件, 参数元组)]，条件里的列名要自己带上 `c.` 前缀，
    因为主查询 LEFT JOIN 了 users（两个表都有 created_at）。
    kind / days 是额外筛；kinds 统计跟着同一组条件走但不含 kind 自身，
    否则选了类型后下拉里只剩一项，看着像坏了。
    """
    def _where(with_kind: bool) -> tuple[str, list]:
        parts, args = [], []
        for sql, a in conds:
            if not sql:
                continue
            parts.append(sql)
            args.extend(a)
        if with_kind and kind:
            parts.append("c.kind=?")
            args.append(kind)
        if days and days > 0:
            parts.append("c.created_at > now() - interval '%d days'" % int(days))
        return ((" WHERE " + " AND ".join(parts)) if parts else ""), args

    sql_where, a = _where(True)
    kwhere, ka = _where(False)

    total = db.q1("SELECT COUNT(*) c FROM agent_calls c" + sql_where, a) or {"c": 0}
    rows = db.q(
        "SELECT c.*, u.username, u.nickname FROM agent_calls c "
        "LEFT JOIN users u ON u.id=c.user_id" + sql_where +
        " ORDER BY c.created_at DESC LIMIT ? OFFSET ?", a + [limit, offset])
    kinds = db.q("SELECT c.kind, COUNT(*) n FROM agent_calls c" + kwhere +
                 " GROUP BY c.kind ORDER BY n DESC", ka)
    return {
        "calls": _shape(rows),
        "total": int(total["c"]),
        "kinds": [{"key": r["kind"], "count": r["n"]} for r in kinds],
        "limit": limit,
        "offset": offset,
    }


def calls_by_token(token_id: str, *, kind: str = "", days: int = 0,
                   limit: int = 50, offset: int = 0) -> dict:
    """某个令牌的调用记录。

    按 token_id 精确筛（不是 token_name —— 名字可以改、可以重名）。
    旧记录没有 token_id，查任何令牌都不会命中，这是对的：
    那时还没记录令牌，硬猜等于造假。
    """
    return _query_calls([("c.token_id=?", (token_id or "",))], kind=kind,
                        days=days, limit=limit, offset=offset)


def legacy_calls(*, kind: str = "", days: int = 0, limit: int = 50,
                 offset: int = 0) -> dict:
    """没记令牌的旧调用（兼容 key 时代 + 加字段之前的历史）。

    管理员专用入口：这些记录没有令牌归属，混进任何令牌页都会误导人。
    """
    return _query_calls([("c.token_id=''", ())], kind=kind, days=days,
                        limit=limit, offset=offset)


def purge(days: int = 180) -> int:
    """清理超过保留期的调用记录。返回删了多少条。"""
    n = int(days or 0)
    if n <= 0:
        n = 180
    r = db.q1("SELECT COUNT(*) c FROM agent_calls "
              "WHERE created_at < now() - interval '%d days'" % n) or {"c": 0}
    db.ex("DELETE FROM agent_calls WHERE created_at < now() - interval '%d days'" % n)
    return int(r["c"]) if r else 0


def clear(user_id: str = "") -> None:
    """清空调用记录。带 user_id 时只清自己的。"""
    if user_id:
        db.ex("DELETE FROM agent_calls WHERE user_id=?", (user_id,))
    else:
        db.ex("DELETE FROM agent_calls")


# ---------------- 提示词 ----------------

def instruction(base_url: str, include_key: bool = True, token: str = "") -> str:
    """给智能体看的提示词（用户复制到自己的 agent 里）。

    token 为空时用占位符：提示词是可以随便看到的，不该把真凭据写死在
    一段可能被截图分享的文本里。用户自己的令牌在「接入 AI」面板单独展示。
    """
    base = (base_url or "").rstrip("/")
    key = token or ("<你的令牌：在「接入 AI」面板生成>" if include_key else "<你的令牌>")
    return f"""你是接入了「全文档」（All Docs）的智能体。全文档是一个私有文档库，存放课件、专利、标准、技术方案与每日日报。

站点地址：{base}
【注意】必须使用 https 与默认端口 443，不要用 http，也不要换端口。

## 一、先验证链路（不需要令牌）
GET {base}/api/agent/ping

返回 JSON 且 ok=true 就说明能连上。这一步失败时先别怀疑令牌——
如果是 403、超时或英文的 policy 类报错，说明被网络中间层（你的平台
出口策略 / 防火墙）拦掉了，需要先让平台把 {base} 加入白名单。

## 二、四个接口

### 1) 检索
POST {base}/api/agent/search
Content-Type: application/json

{{"q": "关键词", "limit": 10, "mode": "exact"}}

可选参数：
  limit   1–50，默认 10
  mode    exact（默认）| fuzzy
  family  只搜某个专题
  kind    只搜某类型：pdf / word / ppt / excel / text / image

返回字段：
  total    命中总数
  ms       耗时（毫秒）
  terms    实际使用的检索词（中文已自动做二元组扩展）
  docs[]   每条含 id / title / kind / family / page_count / size /
           created_at / hit_count（命中处数）/ hit_pages（命中页）/
           score（相关度分）/ snippet（命中原文片段）/ snippet_page

排序已按相关度重排：标题完整命中 > 短语命中 > 分词召回。
mode=exact 没有结果时会自动降级为模糊召回，不会返回空列表。

检索技巧：
  · 中文不必加空格，直接写「个人信息安全」即可（服务端会拆词）
  · 找标准或专利，把编号原样贴进去最准，如「GB/T 35273」「CN202310123456.7」
  · 命中太杂时用 kind / family 收窄，而不是换更长的词

### 2) 读全文
GET {base}/api/agent/doc/{{id}}

返回：
  title / kind / family / batch / tags / page_count / size / summary
  status    pending | parsing | ready | failed
  pages[]   [{{"page": 1, "text": "..."}}] 按页切好
  blocks[]  结构化块（标题 / 段落 / 列表 / 表格 / 代码 / 引用）
  download  该文档的下载路径

status 不是 ready 说明还在解析，等几秒再取。

### 3) 下载原件
GET {base}/api/agent/doc/{{id}}/download

默认直接返回文件字节（响应头带原文件名），PDF / Word / PPT / Excel /
图片都能下。加 ?redirect=1 会改为 302 跳对象存储直链——能省服务器带宽，
但如果你的出口只放行 443，跳转会失败，所以默认不跳。

### 4) 上传入库
POST {base}/api/agent/upload
Content-Type: multipart/form-data

字段：
  files   要传的文件，可重复多次以传多个
  family  专题名（留空则按文件名 / 标准号 / 专利号自动归组）
  batch   批次（可选）
  tags    标签，逗号分隔（可选）

支持格式：PDF / Word(doc,docx,wps) / PPT(ppt,pptx,dps) /
         Excel(xls,xlsx,csv,et) / TXT / Markdown / 图片(png,jpg,webp,gif,bmp,tif，含 OCR)
其它类型（.sh/.exe 等）会被拒绝；单文件上限 200 MB。

返回 files[]，每项 {{id, duplicate, title, size}}：
  duplicate=true 表示库里已有相同内容（按 sha256 去重），不会重复入库，
  此时 id 指向已存在的那份，可直接用于读取或下载。

上传后一般 1–3 秒解析完成（大文件或扫描件更久），期间 status 为 parsing。

## 三、鉴权
请求头二选一：
  Authorization: Bearer {key}
  X-Agent-Key: {key}

令牌在网页「接入 AI」面板生成，**默认 90 天有效期**，过期需要重新生成。
鉴权失败一律返回 401，文案是中文（「未登录」或「令牌无效」）。
若你收到 403 且文案为英文的 policy_xxx / No policy rule matched the request，
那不是本站返回的，是调用方平台的出口策略拦截，需要平台侧放行 {base}。

## 四、推荐工作流
1. 找资料     → /search 取候选，用 snippet 与 hit_pages 判断是否切题
2. 要细节     → /doc/{{id}} 取全文（按页，适合总结与引用）
3. 要原件     → /doc/{{id}}/download
4. 有新资料   → /upload 入库，几秒后即可被检索到
5. 汇报结果   → 带上文档 id 或标题，便于后续追溯

## 五、注意事项
· 地址固定为 {base}（https + 443）
· 每次调用都会被记录，可在网页「接入 AI」面板查看**自己的**调用记录
· 不确定库里有什么时，先用宽泛的词检索一次，再用 kind / family 收窄
· 同一文件重复上传不会产生副本，会返回 duplicate=true
"""