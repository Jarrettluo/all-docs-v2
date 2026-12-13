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
    """给智能体看的提示词（用户复制到自己的 agent 里）。"""
    base = (base_url or "").rstrip("/")
    key = api_key() if include_key else "<你的 API Key>"
    return f"""你是接入了「全文档」（All Docs）的智能体。全文档是一个私有文档库，存放课件、专利、标准、技术方案、每日日报等资料。

## 你能做的四件事

1) 检索
   POST {base}/api/agent/search
   Content-Type: application/json
   {{"q": "关键词", "limit": 10, "mode": "exact"}}

   返回结果已经过相关度重排：标题完整命中 > 短语命中 > 分词召回，
   中文短词会自动做二元组扩展（不会因为少一个字就搜不到）。
   每条结果包含：id、title、kind、page_count、hit_count（命中处数）、
   hit_pages（命中页）、snippet（命中原文片段）、score（相关度分）。
   如果 mode=exact 召回为空，服务端会自动降级为模糊召回。

2) 阅读全文
   GET {base}/api/agent/doc/{{id}}
   返回元信息 + 按页切分的正文（blocks）。适合通读、总结、抽取。

3) 取原文件
   GET {base}/api/agent/doc/{{id}}/download
   返回 302 跳转到预签名直链，可直接下载 PDF/Word/PPT/Excel/图片原件。

4) 上传入库
   POST {base}/api/agent/upload
   multipart/form-data: files=<文件>[, files=<文件2>], family=<专题名>, tags=<逗号分隔>
   支持 PDF / Word / PPT / Excel / CSV / TXT / Markdown / 图片（含 OCR）。
   入库后会自动解析、切页、建检索索引，几秒内即可被搜索到。

## 鉴权
在请求头带上：Authorization: Bearer {key}
（也可以用 X-Agent-Key: {key}，便于不方便改 header 的场景）

## 推荐工作流
先 /search 拿候选 → 用 snippet 与 hit_pages 判断是否切题 →
需要细节就 /doc 取全文，需要原件就 /download →
读完有新资料就 /upload 补进库里，下次检索即可命中。
"""