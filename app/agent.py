"""智能体接入：检索 / 阅读 / 下载 / 上传 + 调用记录。

设计取舍：
- 全文档本身没有登录体系（单用户私有库），智能体接口用一个独立的 API Key
  做「防误用」而非「防越权」——有 key 才能调，避免被爬。
- 每次调用都写 agent_calls，页面上能看到谁在什么时候查了什么。
"""
from __future__ import annotations

import os
import secrets
import time

from . import db

KEY_PATH = os.environ.get("AGENT_KEY_PATH", "")


def _key_path() -> str:
    if KEY_PATH:
        return KEY_PATH
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "data", "agent_key.txt")


def api_key() -> str:
    """读取或首次生成 agent key（持久化到 data/agent_key.txt）。"""
    env = os.environ.get("AGENT_API_KEY", "").strip()
    if env:
        return env
    path = _key_path()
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


def check_key(headers, query_key: str = "") -> bool:
    want = api_key()
    got = (query_key or "").strip()
    if not got:
        auth = (headers.get("authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            got = auth[7:].strip()
        else:
            got = (headers.get("x-agent-key") or "").strip()
    return bool(got) and secrets.compare_digest(got, want)


def log(kind: str, *, query: str = "", doc_id: str = "", results: int = 0,
        ms: int = 0, agent: str = "", ip: str = "", status: str = "ok",
        detail: str = "") -> None:
    try:
        db.ex(
            "INSERT INTO agent_calls(id,kind,query,doc_id,results,ms,agent,ip,status,detail,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (db.new_id(), kind, (query or "")[:300], doc_id, results, ms,
             (agent or "")[:80], (ip or "")[:64], status, (detail or "")[:300], db.now()))
    except Exception:
        pass


def recent(limit: int = 50) -> dict:
    rows = db.q("SELECT * FROM agent_calls ORDER BY created_at DESC LIMIT ?", (limit,))
    stat = db.q1("SELECT COUNT(*) c FROM agent_calls") or {"c": 0}
    today = db.q1("SELECT COUNT(*) c FROM agent_calls WHERE created_at::date = CURRENT_DATE") or {"c": 0}
    by_kind = db.q("SELECT kind, COUNT(*) c FROM agent_calls GROUP BY kind ORDER BY c DESC")
    calls = []
    for r in rows:
        d = dict(r)
        ca = d.get("created_at")
        if ca is not None and not isinstance(ca, str):
            try:
                d["created_at"] = ca.strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                d["created_at"] = str(ca)
        calls.append(d)
    return {
        "calls": calls,
        "total": stat["c"],
        "today": today["c"],
        "kinds": [{"key": r["kind"], "count": r["c"]} for r in by_kind],
    }


def clear() -> None:
    db.ex("DELETE FROM agent_calls")


def instruction(base_url: str, include_key: bool = True) -> str:
    """给智能体看的提示词（用户复制到自己的 agent 里）。

    注意：这里是 f-string，JSON 示例中的花括号要写成双花括号。
    """
    base = (base_url or "").rstrip("/")
    key = api_key() if include_key else "<你的 API Key>"
    return f"""你是接入了「全文档」（All Docs）的智能体。全文档是一个私有文档库，存放课件、专利、标准、技术方案与每日日报。

站点地址：{base}
⚠️ 必须使用 https 与默认端口 443，不要用 http，也不要换端口。

## 一、先验证链路（不需要 Key）
GET {base}/api/agent/ping

返回 JSON 且 ok=true 就说明能连上。这一步失败时先别怀疑 Key——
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

鉴权失败一律返回 401，文案是中文（「未登录」或「API Key 无效」）。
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
· 每次调用都会被记录，可在网页「接入 AI」面板查看调用记录
· 不确定库里有什么时，先用宽泛的词检索一次，再用 kind / family 收窄
· 同一文件重复上传不会产生副本，会返回 duplicate=true
"""
