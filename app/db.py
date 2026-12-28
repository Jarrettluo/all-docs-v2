"""PostgreSQL 数据层：文档、分页文本、检索块、合集、分享、阅读进度。

连接：DATABASE_URL=postgresql://user:pw@host:port/db
检索：
  - 精确命中：jieba 分词 → tsvector('simple') + GIN 索引 + ts_rank_cd
  - 模糊命中：pg_trgm（GIN trgm 索引）相似度召回
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from typing import Any, Iterable

from . import geoip, timeutil

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://alldocs:alldocs@127.0.0.1:5433/alldocs")

_lock = threading.RLock()
_pool = None


SCHEMA = """
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS docs (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'other',
  doc_no TEXT DEFAULT '',
  family TEXT DEFAULT '',
  batch TEXT DEFAULT '',
  tags TEXT DEFAULT '[]',
  year TEXT DEFAULT '',
  publisher TEXT DEFAULT '',
  mime TEXT DEFAULT '',
  ext TEXT DEFAULT '',
  size BIGINT DEFAULT 0,
  sha256 TEXT UNIQUE,
  stored TEXT DEFAULT '',
  thumb TEXT DEFAULT '',
  page_count INT DEFAULT 0,
  char_count INT DEFAULT 0,
  status TEXT DEFAULT 'pending',
  error TEXT DEFAULT '',
  note TEXT DEFAULT '',
  ocr INT DEFAULT 0,
  blocks TEXT DEFAULT '',
  -- 卡片封面用的一小段内容摘录。
  -- 为什么不现算：/api/docs 一次要出 60 份，逐份解析 blocks（最大 600KB）
  -- 会把列表接口拖慢；存成短字符串后取数零成本。
  excerpt TEXT DEFAULT '',
  meta TEXT DEFAULT '{}',
  created_at TEXT DEFAULT '',
  updated_at TEXT DEFAULT '',
  title_trgm TEXT GENERATED ALWAYS AS (lower(title)) STORED
);
CREATE INDEX IF NOT EXISTS idx_docs_kind ON docs(kind);
CREATE INDEX IF NOT EXISTS idx_docs_family ON docs(family);
CREATE INDEX IF NOT EXISTS idx_docs_batch ON docs(batch);
CREATE INDEX IF NOT EXISTS idx_docs_created ON docs(created_at);
CREATE INDEX IF NOT EXISTS idx_docs_title_trgm ON docs USING gin (title_trgm gin_trgm_ops);

CREATE TABLE IF NOT EXISTS pages (
  doc_id TEXT NOT NULL,
  page INT NOT NULL,
  text TEXT DEFAULT '',
  PRIMARY KEY (doc_id, page)
);

-- 检索块：一页一条；tokens 为 jieba 空格分词，tsv 自动生成
CREATE TABLE IF NOT EXISTS chunks (
  id BIGSERIAL PRIMARY KEY,
  doc_id TEXT NOT NULL,
  page INT DEFAULT 0,
  text TEXT NOT NULL DEFAULT '',
  tokens TEXT NOT NULL DEFAULT '',
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', tokens)) STORED
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
CREATE INDEX IF NOT EXISTS idx_chunks_tsv ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS idx_chunks_text_trgm ON chunks USING gin (text gin_trgm_ops);

CREATE TABLE IF NOT EXISTS collections (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  note TEXT DEFAULT '',
  created_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS collection_docs (
  collection_id TEXT NOT NULL,
  doc_id TEXT NOT NULL,
  seq INT DEFAULT 0,
  PRIMARY KEY (collection_id, doc_id)
);

-- 阅读进度：多用户下按 (user_id, doc_id) 唯一，各人互不覆盖
CREATE TABLE IF NOT EXISTS progress (
  user_id TEXT NOT NULL DEFAULT '',
  doc_id TEXT NOT NULL,
  page INT DEFAULT 1,
  pct REAL DEFAULT 0,
  scroll REAL DEFAULT 0,
  updated_at TEXT DEFAULT '',
  PRIMARY KEY (user_id, doc_id)
);

CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  doc_id TEXT NOT NULL,
  kind TEXT DEFAULT 'parse',
  state TEXT DEFAULT 'queued',
  message TEXT DEFAULT '',
  created_at TEXT DEFAULT ''
);

-- 用户：单库多用户。角色只决定默认权限，perms 非空时以它为准（JSON 数组）。
-- perms 留空 = 跟随角色预设；想给某人单独加/减权，就写一份明确的清单。
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  username TEXT UNIQUE NOT NULL,
  nickname TEXT DEFAULT '',
  password_hash TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT 'user',
  perms TEXT DEFAULT '',
  enabled INT DEFAULT 1,
  note TEXT DEFAULT '',
  created_at TEXT DEFAULT '',
  last_login TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);
-- 老库升级：补上昵称列（可空，不影响已有数据）
ALTER TABLE users ADD COLUMN IF NOT EXISTS nickname TEXT DEFAULT '';
-- 智能体令牌的「版本号」：令牌由 HMAC(密钥, 用户id+版本) 派生，
-- 吊销时把版本号 +1，旧令牌就再也派生不出来了。
-- 这样令牌明文不必存库（只存哈希），但随时能重新算出来塞进提示词。
ALTER TABLE users ADD COLUMN IF NOT EXISTS agent_key_ver INT DEFAULT 0;
-- 界面语言与时区：空 = 跟随请求（Accept-Language / 浏览器时区）
ALTER TABLE users ADD COLUMN IF NOT EXISTS lang TEXT DEFAULT '';
ALTER TABLE users ADD COLUMN IF NOT EXISTS tz TEXT DEFAULT '';

-- 迁移：给已有表补上归属者（NULL/空 = 公共，所有能查看的人可见）
ALTER TABLE docs ADD COLUMN IF NOT EXISTS owner_id TEXT DEFAULT '';
ALTER TABLE collections ADD COLUMN IF NOT EXISTS user_id TEXT DEFAULT '';
ALTER TABLE progress ADD COLUMN IF NOT EXISTS user_id TEXT DEFAULT '';

-- 按归属者过滤/统计要索引：管理页「按上传者筛选」、合集列表按用户过滤
CREATE INDEX IF NOT EXISTS idx_docs_owner ON docs(owner_id);
CREATE INDEX IF NOT EXISTS idx_collections_user ON collections(user_id);

-- 版本历史：同一份文档被替换时，旧版本留在这里。
-- 为什么不复用 docs 表：一个版本不是「一份文档」——不该出现在书架、
-- 不该被检索命中、不该有独立分享；混在 docs 里要靠一堆标记位区分，
-- 早晚出错。单独一张表最省心。
CREATE TABLE IF NOT EXISTS doc_versions (
  id TEXT PRIMARY KEY,
  doc_id TEXT NOT NULL,
  stored TEXT DEFAULT '',
  ext TEXT DEFAULT '',
  mime TEXT DEFAULT '',
  size BIGINT DEFAULT 0,
  sha256 TEXT DEFAULT '',
  page_count INT DEFAULT 0,
  char_count INT DEFAULT 0,
  title TEXT DEFAULT '',
  note TEXT DEFAULT '',
  created_at TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_docver_doc ON doc_versions(doc_id, created_at DESC);

-- 回收站：软删除标记。空串 = 正常，有时间 = 在回收站里。
-- 为什么软删：delete_doc 原来是 DELETE FROM docs + 删对象存储文件，
-- 误删就永久消失，连备份都得整库恢复。主流文档系统都有回收站。
ALTER TABLE docs ADD COLUMN IF NOT EXISTS deleted_at TEXT DEFAULT '';
-- 部分索引：几乎所有查询都带「未删」条件，只索引存活行更省空间
CREATE INDEX IF NOT EXISTS idx_docs_alive ON docs(created_at DESC)
  WHERE COALESCE(deleted_at,'')='';
CREATE INDEX IF NOT EXISTS idx_docs_deleted ON docs(deleted_at)
  WHERE COALESCE(deleted_at,'')<>'';

-- 老数据的类型修正（2026-12-22）。
-- md 与 html 原来都归成 text/other，和 txt 混在一起没法按类型筛。
-- 这里把存量的纠正过来；新上传的由 parse.KIND_BY_EXT 直接给对。
-- 都是幂等的 UPDATE，重复执行无副作用。
UPDATE docs SET kind='markdown'
  WHERE ext IN ('md','markdown') AND kind IN ('text','');
UPDATE docs SET kind='html'
  WHERE ext IN ('html','htm') AND kind IN ('text','other','');

-- 历史遗留的非法 kind（以前手工导入时写过中文名）。
-- kind 不在白名单里会让侧栏冒出「著作提要」「技术方案」这种伪分类，
-- 而且这些值在编辑下拉里选不中，用户改都没法改回去。
UPDATE docs SET kind='report'
  WHERE kind IN ('著作提要','技术方案');

-- progress 原本以 doc_id 为唯一键（单用户时代），多用户下会互相覆盖。
-- 改成 (user_id, doc_id) 唯一。旧数据 user_id 为空串，保留不丢。
DO $$
DECLARE pk_name text;
BEGIN
  SELECT conname INTO pk_name FROM pg_constraint
   WHERE conrelid = 'progress'::regclass AND contype = 'p';
  IF pk_name IS NOT NULL THEN
    EXECUTE format('ALTER TABLE progress DROP CONSTRAINT %I', pk_name);
  END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS uq_progress_user_doc ON progress(user_id, doc_id);

-- 分享：临时/永久、可选密码、下载次数限制
CREATE TABLE IF NOT EXISTS shares (
  id TEXT PRIMARY KEY,
  token TEXT UNIQUE NOT NULL,
  doc_id TEXT NOT NULL,
  password_hash TEXT DEFAULT '',
  expires_at TIMESTAMPTZ,
  max_downloads INT DEFAULT 0,
  downloads INT DEFAULT 0,
  note TEXT DEFAULT '',
  created_by TEXT DEFAULT '',
  created_at TIMESTAMPTZ DEFAULT now(),
  last_access TIMESTAMPTZ
);
ALTER TABLE shares ADD COLUMN IF NOT EXISTS created_by TEXT DEFAULT '';
-- 分享范围：doc = 单份文档（原有行为）；family = 整个专题（一个系列都能看）
ALTER TABLE shares ADD COLUMN IF NOT EXISTS scope TEXT DEFAULT 'doc';
ALTER TABLE shares ADD COLUMN IF NOT EXISTS family TEXT DEFAULT '';
-- 浏览次数（与 downloads 分开统计：有人只看不下载）
ALTER TABLE shares ADD COLUMN IF NOT EXISTS views INT DEFAULT 0;
-- 吊销：文档进回收站时连带吊销外链。
-- 不复用 expires_at 是因为语义不同 —— 过期是「时间到了」，
-- 吊销是「主动作废」，列表里要能看出区别。
ALTER TABLE shares ADD COLUMN IF NOT EXISTS revoked INT DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_shares_doc ON shares(doc_id);
-- 分享列表按创建人过滤，没索引时用户多了会全表扫
CREATE INDEX IF NOT EXISTS idx_shares_user ON shares(created_by);
CREATE INDEX IF NOT EXISTS idx_shares_token ON shares(token);
CREATE INDEX IF NOT EXISTS idx_shares_scope ON shares(scope, family);

-- 智能体令牌：按用户签发、带有效期。
-- 早期是一个全局 key 存在文件里，谁拿到都能用、也没法追溯是谁调的；
-- 现在改成一人一 token，调用记录能归到具体用户，也能单独吊销。
CREATE TABLE IF NOT EXISTS agent_tokens (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  name TEXT DEFAULT '',
  token_hash TEXT UNIQUE NOT NULL,
  expires_at TIMESTAMPTZ,
  enabled INT DEFAULT 1,
  created_at TIMESTAMPTZ DEFAULT now(),
  last_used TIMESTAMPTZ,
  use_count BIGINT DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_agent_tokens_user ON agent_tokens(user_id);
-- 明文只展示一次（创建时），库里只留 sha256

-- 审计日志：谁在什么时候做了什么（上传/下载/查看/删除/分享/登录…）
-- 与 agent_calls 分开：那张表记的是"机器调用接口"，
-- 这张记的是"人的行为"，两者的保留期与查询方式都不一样。
CREATE TABLE IF NOT EXISTS audit_logs (
  id TEXT PRIMARY KEY,
  user_id TEXT DEFAULT '',
  username TEXT DEFAULT '',
  action TEXT NOT NULL,
  target_type TEXT DEFAULT '',
  target_id TEXT DEFAULT '',
  target_name TEXT DEFAULT '',
  ip TEXT DEFAULT '',
  ip_region TEXT DEFAULT '',
  ua TEXT DEFAULT '',
  detail TEXT DEFAULT '',
  created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_user ON audit_logs(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_logs(action);
CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_logs(target_id);

-- 分享访问记录：谁在什么时候打开了分享链接
CREATE TABLE IF NOT EXISTS share_visits (
  id TEXT PRIMARY KEY,
  share_id TEXT NOT NULL,
  token TEXT DEFAULT '',
  ip TEXT DEFAULT '',
  ip_region TEXT DEFAULT '',
  ua TEXT DEFAULT '',
  action TEXT DEFAULT 'view',
  created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_share_visits_share ON share_visits(share_id);

-- 专题（family）实体化。
--
-- 以前 docs.family 只是一个字符串：改名要 UPDATE 几百行、分享表存的是
-- 字符串快照（改名就断链）、也没处放简介/讲师/封面。
-- 现在提升成实体表：文档通过 family_id 指向它，改名只改一行。
-- docs.family 保留为「显示名快照」，两个字段由代码保持同步 ——
-- 好处是所有既有的按字符串分组的 SQL 一行都不用改。
CREATE TABLE IF NOT EXISTS families (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT DEFAULT 'misc',
  description TEXT DEFAULT '',
  lecturer TEXT DEFAULT '',
  cover TEXT DEFAULT '',
  owner_id TEXT DEFAULT '',
  visibility TEXT DEFAULT 'internal',
  allow_member_share INT DEFAULT 1,
  status TEXT DEFAULT 'active',
  sort_mode TEXT DEFAULT 'manual',
  auto INT DEFAULT 0,
  sort INT DEFAULT 0,
  created_at TEXT DEFAULT '',
  updated_at TEXT DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_families_name ON families(name);
CREATE INDEX IF NOT EXISTS idx_families_status ON families(status);

-- 归属：一份文档最多属于一个专题（一对一）。
-- 多对多的需求由「合集」(collection_docs) 与「标签」(docs.tags) 承担，
-- 不在这里做 —— 否则「这份东西到底归档在哪」会没有唯一答案。
ALTER TABLE docs ADD COLUMN IF NOT EXISTS family_id TEXT DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_docs_family_id ON docs(family_id);
-- 专题内手动排序位。sort_mode='manual' 时按它排，否则按时间。
ALTER TABLE docs ADD COLUMN IF NOT EXISTS family_seq INT DEFAULT 0;

-- 卡片封面的内容摘录（老库补列 + 首次启动回填）
ALTER TABLE docs ADD COLUMN IF NOT EXISTS excerpt TEXT DEFAULT '';

-- 分享绑 id：改名不再打断已发出的外链
ALTER TABLE shares ADD COLUMN IF NOT EXISTS family_id TEXT DEFAULT '';

-- 站点设置：管理员在系统管理页能改的运营参数（回收站保留天数、定时周期…）
-- 为什么放库而不是 .env：改 .env 要重启进程，是运维动作；这些是运营参数，
-- 点两下就该生效。取值优先级：app_settings > 环境变量默认 > 代码默认。
CREATE TABLE IF NOT EXISTS app_settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT '',
  updated_at TIMESTAMPTZ DEFAULT now()
);

-- 定时任务执行记录（系统管理页「上次跑了什么、跑了多少」的数据来源）
-- 只留最近 40 条/任务（tasks._prune），这张表不会自己长成需要清理的表。
CREATE TABLE IF NOT EXISTS sched_runs (
  id TEXT PRIMARY KEY,
  job TEXT NOT NULL,
  started_at TIMESTAMPTZ DEFAULT now(),
  ms INT DEFAULT 0,
  ok INT DEFAULT 1,
  n INT DEFAULT 0,
  detail TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sched_runs_job ON sched_runs(job, started_at DESC);

-- 热榜的部分索引：只索引「阅读/下载」这两类动作。
-- 全表按 created_at 的索引在热榜查询里用不上（还要过滤 action），
-- 用部分索引后「最近 N 天」的范围扫描只碰窗口内的行，实测 33 万行从 4.4s → 1.6s。
CREATE INDEX IF NOT EXISTS idx_audit_time_actions ON audit_logs(created_at)
  WHERE action IN ('view','download');

-- 智能体调用记录：谁在什么时候查了什么、读/传了哪份文档
CREATE TABLE IF NOT EXISTS agent_calls (
  id TEXT PRIMARY KEY,
  kind TEXT DEFAULT 'search',
  query TEXT DEFAULT '',
  doc_id TEXT DEFAULT '',
  results INT DEFAULT 0,
  ms INT DEFAULT 0,
  agent TEXT DEFAULT '',
  ip TEXT DEFAULT '',
  ip_region TEXT DEFAULT '',
  status TEXT DEFAULT 'ok',
  detail TEXT DEFAULT '',
  user_id TEXT DEFAULT '',
  created_at TIMESTAMPTZ DEFAULT now()
);
ALTER TABLE agent_calls ADD COLUMN IF NOT EXISTS user_id TEXT DEFAULT '';
-- 令牌归属：记录「这次调用用的是哪个令牌」。
-- token_name 是快照（令牌删掉后旧记录仍能看出当时叫什么），所以不是外键。
ALTER TABLE agent_calls ADD COLUMN IF NOT EXISTS token_id TEXT DEFAULT '';
ALTER TABLE agent_calls ADD COLUMN IF NOT EXISTS token_name TEXT DEFAULT '';
ALTER TABLE agent_calls ADD COLUMN IF NOT EXISTS ip_region TEXT DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_agent_calls_time ON agent_calls(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_calls_user ON agent_calls(user_id);
CREATE INDEX IF NOT EXISTS idx_agent_calls_token ON agent_calls(token_id);

-- 用户检索记录：人在检索框里输入了什么、搜出多少（管理页「检索」分页用）
-- 只在 q 非空时写；打字延续 / 连续点筛选会被合并成一条，见 searchlog.py 的说明。
CREATE TABLE IF NOT EXISTS search_logs (
  id TEXT PRIMARY KEY,
  user_id TEXT DEFAULT '',
  username TEXT DEFAULT '',
  q TEXT DEFAULT '',
  filters TEXT DEFAULT '{}',
  total INT DEFAULT 0,
  hits INT DEFAULT 0,
  top TEXT DEFAULT '[]',
  ms INT DEFAULT 0,
  ip TEXT DEFAULT '',
  ip_region TEXT DEFAULT '',
  repeats INT DEFAULT 1,
  created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_search_logs_time ON search_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_search_logs_user ON search_logs(user_id);

-- IP 归属地（离线 ip2region，写记录时一并落库）：
-- 老库补列；存量数据的回填见 _backfill_ip_regions()
ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS ip_region TEXT DEFAULT '';
ALTER TABLE share_visits ADD COLUMN IF NOT EXISTS ip_region TEXT DEFAULT '';
ALTER TABLE search_logs ADD COLUMN IF NOT EXISTS ip_region TEXT DEFAULT '';
"""


def _get_pool():
    global _pool
    if _pool is None:
        from psycopg_pool import ConnectionPool
        from psycopg.rows import dict_row

        _pool = ConnectionPool(
            DATABASE_URL, min_size=1, max_size=8, open=True,
            kwargs={"row_factory": dict_row, "autocommit": True},
        )
    return _pool


def _sql(sql: str) -> str:
    """把 SQLite 风格的 ? 占位符换成 %s。"""
    return sql.replace("?", "%s")


def init() -> None:
    with _lock:
        pool = _get_pool()
        with pool.connection() as c:
            c.execute(SCHEMA)
        _backfill_families()
        _backfill_excerpt()
        _backfill_ip_regions()


_IP_TABLES = ("audit_logs", "search_logs", "agent_calls", "share_visits")


def _backfill_ip_regions() -> None:
    """给存量记录补 IP 归属地（写入时已经开始记，这里补历史上的）。

    为什么按「不同的 IP」批量 UPDATE，而不是逐行：
    700 条审计里只有 27 个不同 IP，逐行就是 700 次查库 + 700 次解析；
    按 IP 分组一次 UPDATE 就搞定。幂等：只挑 ip_region='' 的行，
    所以重启多少次都只处理还没算过的；算不出来的写 '-'（见 geoip.label），
    不会再被挑中 —— 不然后面每次启动都要把解析不了的重算一遍。
    """
    for table in _IP_TABLES:
        try:
            rows = q(
                f"SELECT ip, COUNT(*) c FROM {table} "
                "WHERE COALESCE(ip,'')<>'' AND COALESCE(ip_region,'')='' "
                "GROUP BY ip ORDER BY c DESC LIMIT 5000")
        except Exception:
            continue
        for r in rows:
            ip = r.get("ip") or ""
            try:
                ex(f"UPDATE {table} SET ip_region=? "
                   "WHERE ip=? AND COALESCE(ip_region,'')=''",
                   (geoip.label(ip)[:64], ip))
            except Exception:
                pass


def _backfill_families() -> None:
    """把存量 docs.family 字符串回填成 families 行。幂等。

    为什么要回填而不是让代码兼容两种：专题页/分享/改名都只认 family_id，
    留一半文档只有字符串会让它们从页面上消失。

    auto=1 的判定：份数 <= 1 的一律标成自动归组（那三个伪专题
    GB/T35273、CN202310123456.7、测试 就是这么来的），
    管理员在专题页能一眼看到并解散。
    """
    try:
        rows = q(f"SELECT family, COUNT(*) c FROM docs "
                 f"WHERE COALESCE(family,'')<>'' AND {ALIVE} GROUP BY family")
    except Exception:
        return
    for r in rows:
        name = (r.get("family") or "").strip()
        if not name:
            continue
        try:
            hit = q1("SELECT id FROM families WHERE name=?", (name,))
            if hit:
                fid = hit["id"]
            else:
                fid = new_id()
                auto = 1 if int(r.get("c") or 0) <= 1 else 0
                ex("INSERT INTO families(id,name,kind,auto,created_at,updated_at) "
                   "VALUES(?,?,?,?,?,?) ON CONFLICT(name) DO NOTHING",
                   (fid, name, "misc", auto, now(), now()))
                got = q1("SELECT id FROM families WHERE name=?", (name,))
                fid = got["id"] if got else fid
            ex("UPDATE docs SET family_id=? WHERE family=? AND COALESCE(family_id,'')=''",
               (fid, name))
            ex("UPDATE shares SET family_id=? WHERE family=? AND COALESCE(family_id,'')=''",
               (fid, name))
        except Exception:
            continue


def make_excerpt(blocks: list, limit: int = 150) -> str:
    """从解析块里取一小段可读文本给卡片封面用。

    取前几块里有内容的 text，压掉多余空白。不含标题 —— 标题卡片上已经有了。
    """
    parts: list[str] = []
    for b in (blocks or []):
        if not isinstance(b, dict):
            continue
        t = (b.get("text") or "").strip()
        if not t:
            continue
        # 跳过纯页码/页眉这类噪声
        if len(t) < 8:
            continue
        parts.append(t)
        if sum(len(x) for x in parts) >= limit:
            break
    out = " ".join(parts)
    out = " ".join(out.split())
    if len(out) > limit:
        out = out[:limit].rstrip() + "…"
    return out


def _backfill_excerpt() -> None:
    """给没有 excerpt 的存量文档补一段摘录。幂等、只跑一次。"""
    try:
        rows = q(f"SELECT id, blocks FROM docs WHERE COALESCE(excerpt,'')='' "
                 f"AND COALESCE(blocks,'')<>'' AND {ALIVE} LIMIT 2000")
    except Exception:
        return
    for r in rows:
        try:
            blocks = json.loads(r.get("blocks") or "[]")
        except Exception:
            continue
        text = make_excerpt(blocks)
        if text:
            try:
                ex("UPDATE docs SET excerpt=%s WHERE id=%s", (text, r["id"]))
            except Exception:
                pass


def q(sql: str, args: Iterable[Any] = ()) -> list[dict]:
    pool = _get_pool()
    with pool.connection() as c:
        cur = c.execute(_sql(sql), tuple(args))
        try:
            return cur.fetchall() or []
        except Exception:
            return []


def q1(sql: str, args: Iterable[Any] = ()) -> dict | None:
    rows = q(sql, args)
    return rows[0] if rows else None


def ex(sql: str, args: Iterable[Any] = ()) -> None:
    pool = _get_pool()
    with pool.connection() as c:
        c.execute(_sql(sql), tuple(args))


def exmany(sql: str, rows: Iterable[Iterable[Any]]) -> None:
    rows = [tuple(r) for r in rows]
    if not rows:
        return
    pool = _get_pool()
    with pool.connection() as c:
        with c.cursor() as cur:
            cur.executemany(_sql(sql), rows)


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def row_to_doc(row: dict, *, with_text: bool = False) -> dict:
    d = dict(row)
    # docs.created_at / updated_at 是按 APP_TZ 写的裸时间串（TEXT），
    # 在别的时区看要把钟面值换过去，否则比用户当地时间差一个时区差。
    for _k in ("created_at", "updated_at"):
        if isinstance(d.get(_k), str) and d.get(_k):
            d[_k] = timeutil.naive_from_app_tz(d[_k])
    for k in ("tags", "meta"):
        if isinstance(d.get(k), str):
            try:
                d[k] = json.loads(d.get(k) or ("[]" if k == "tags" else "{}"))
            except Exception:
                d[k] = [] if k == "tags" else {}
    d.pop("blocks", None)
    d.pop("title_trgm", None)
    if with_text:
        d.pop("stored", None)

    # 展示用标题：带上扩展名。
    #
    # 为什么不直接改 title 字段：title 是这个文档的「名字」，
    # 编辑框里预填的也是它。如果把 .md 写进 title，
    # 用户点保存时后端会再把 title 原样存回去（带着后缀），
    # 下次显示又追加一次 → 变成 xxx.md.md.md。
    # 所以只加一个派生字段，展示层用它，编辑层仍用 title。
    d["display_title"] = _with_ext(d.get("title") or "", d.get("ext") or "")
    return d


def _with_ext(title: str, ext: str) -> str:
    """标题 + 扩展名（标题已带同后缀就不重复加）。"""
    title = (title or "").strip()
    ext = (ext or "").strip().lower().lstrip(".")
    if not ext:
        # 早期记录 ext 可能为空，从 stored 里猜
        return title
    if title.lower().endswith("." + ext):
        return title
    return f"{title}.{ext}"


# 存活条件：几乎所有业务查询都要带，抽成常量避免写漏
# （写漏一处就是「已删文档还能搜到/点开」，这种 bug 很难测出来）
ALIVE = "COALESCE(deleted_at,'')=''"


def doc_by_id(doc_id: str, *, include_deleted: bool = False) -> dict | None:
    """按 id 取文档。默认只返回存活文档。

    回收站/恢复/彻底删除需要拿到已删的，传 include_deleted=True。
    """
    sql = "SELECT * FROM docs WHERE id=?"
    if not include_deleted:
        sql += " AND " + ALIVE
    r = q1(sql, (doc_id,))
    return dict(r) if r else None


# ---------- 检索块 ----------

def replace_chunks(doc_id: str, chunks: list[tuple[int, str]]) -> None:
    """chunks: [(page, text)]；同步写入 jieba 分词结果供 tsvector 使用。"""
    from . import parse

    ex("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
    rows = [(doc_id, p, t, parse.tokenize(t)) for p, t in chunks if t and t.strip()]
    exmany("INSERT INTO chunks(doc_id,page,text,tokens) VALUES(?,?,?,?)", rows)


def fts_insert(doc_id: str, page: int, tokens: str) -> None:
    """兼容旧接口：分块已由 replace_chunks 统一写入，这里保留空实现。"""
    return None


def fts_clear(doc_id: str) -> None:
    """兼容旧接口：分块随 replace_chunks 覆盖，这里保留空实现。"""
    return None


def set_status(doc_id: str, status: str, error: str = "") -> None:
    ex("UPDATE docs SET status=?, error=?, updated_at=? WHERE id=?",
       (status, error or "", now(), doc_id))


def stats() -> dict:
    # 统计只算存活文档：回收站里的不该出现在「共 N 份」里
    alive = ALIVE
    total = q1(f"SELECT COUNT(*) c, COALESCE(SUM(size),0) s FROM docs WHERE {alive}")
    kinds = {r["kind"]: r["c"] for r in
             q(f"SELECT kind, COUNT(*) c FROM docs WHERE {alive} GROUP BY kind")}
    families = q1(f"SELECT COUNT(DISTINCT family) c FROM docs WHERE family<>'' AND {alive}")
    batches = q1(f"SELECT COUNT(DISTINCT batch) c FROM docs WHERE batch<>'' AND {alive}")
    pages = q1(f"SELECT COALESCE(SUM(page_count),0) c FROM docs WHERE {alive}")
    chars = q1(f"SELECT COALESCE(SUM(char_count),0) c FROM docs WHERE {alive}")
    return {
        "docs": total["c"] if total else 0,
        "bytes": int(total["s"]) if total else 0,
        "kinds": kinds,
        "families": families["c"] if families else 0,
        "batches": batches["c"] if batches else 0,
        "pages": pages["c"] if pages else 0,
        "chars": chars["c"] if chars else 0,
    }


def health() -> dict:
    try:
        r = q1("SELECT version() v")
        return {"ok": True, "server": (r["v"] if r else "")[:40]}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}