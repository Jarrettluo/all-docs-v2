"""FastAPI 应用：文档库 API + 阅读页 + 静态前端。"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
import urllib.parse
from typing import Optional

from fastapi import Body, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               RedirectResponse, Response, StreamingResponse)
from fastapi.staticfiles import StaticFiles

from . import (agent, auth, db, parse as parser, search as searcher, service,
               share, store, users)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "static")

app = FastAPI(title="All Docs · 课件与文档库", docs_url=None, openapi_url="/api/openapi.json")
class SafeGZipMiddleware(GZipMiddleware):
    """GZip，但绝不压二进制流与分段请求。

    Starlette 的 GZipMiddleware 不判断 Content-Type，也不看 Range：
    给 206 Partial Content 加 content-encoding: gzip 会让字节数与
    Content-Range 对不上，PDF.js / 视频播放器这类按字节分段取数的
    客户端会直接判定「服务端不支持 Range」→ 退回整包下载。
    """

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            path = scope.get("path", "")
            headers = dict(scope.get("headers") or [])
            if b"range" in headers or path.endswith("/raw"):
                await self.app(scope, receive, send)
                return
        await super().__call__(scope, receive, send)


app.add_middleware(SafeGZipMiddleware, minimum_size=1200)


# ---------------- 鉴权中间件 ----------------
# 公开路径：登录页、静态资源、分享链接（自带 token/密码/有效期）
PUBLIC_EXACT = {
    "/login", "/api/login", "/api/logout", "/api/auth/state",
    "/register", "/api/register", "/api/register_state",
    "/favicon.ico", "/robots.txt", "/healthz",
    # 连通性探针：不需要登录/Key，用来区分"网络到不了"和"鉴权失败"
    "/api/agent/ping",
}
PUBLIC_PREFIX = ("/static/", "/s/", "/api/s/")

# HTML 原件要放进 iframe：认证改用 URL 里的短期签名（见 _check_html_token）
HTML_RAW_SUFFIX = "/raw-html"


def _is_html_raw(path: str) -> bool:
    return path.startswith("/api/doc/") and path.endswith(HTML_RAW_SUFFIX)


def _is_public(path: str) -> bool:
    if path in PUBLIC_EXACT:
        return True
    return any(path.startswith(x) for x in PUBLIC_PREFIX)


def _share_doc_id(request: Request) -> str:
    """若请求带了有效的分享 token，返回它授权的 doc_id，否则空串。

    分享链接要能「浏览」而不只是下载，所以阅读页会以 ?share=<token>
    调 /api/doc/{id}/* 只读接口。这里只放行该 token 绑定的那一份文档。
    """
    tok = (request.query_params.get("share") or "").strip()
    if not tok:
        return ""
    row = share.get_by_token(tok)
    if not row or share.is_expired(row):
        return ""
    return row["doc_id"]


def _current_user(request: Request) -> dict | None:
    """从会话 Cookie 解出当前用户（每次读库，保证改权限/停用立即生效）。

    旧版会话（v=1）没有 uid，升级后直接视为未登录，让用户重新登录一次。
    """
    data = auth.session_payload(request.cookies.get(auth.COOKIE_NAME, ""))
    if not data:
        return None
    uid = (data.get("uid") or "").strip()
    if not uid:
        return None
    row = users.by_id(uid)
    if not row or not row.get("enabled", 1):
        return None
    return row


def _require(request: Request, perm: str) -> dict:
    """取当前用户并要求指定权限；不足直接 403。"""
    row = _current_user(request)
    if not row:
        raise HTTPException(401, "未登录")
    if not users.has_perm(row, perm):
        raise HTTPException(403, f"需要「{users.PERM_LABEL.get(perm, perm)}」权限")
    return row


def _authed(request: Request) -> bool:
    # 1) 会话 Cookie（人用浏览器）
    if _current_user(request):
        return True
    # 2) 智能体 Bearer key（agent 无人值守调用）
    if request.url.path.startswith("/api/agent/"):
        if agent.check_key(request.headers):
            return True
    # 3) 分享 token：只读放行它自己那份文档（GET/HEAD + 进度上报）
    path = request.url.path
    if path.startswith("/api/doc/"):
        seg = path.split("/")
        if len(seg) >= 4:
            doc_id = seg[3]
            allowed = request.method in ("GET", "HEAD") or path.endswith("/progress")
            if allowed and _share_doc_id(request) == doc_id:
                return True
    return False


# ---- 路径 → 所需能力 ----
# 集中判定，避免在每个路由里重复写权限校验（漏一个就是漏洞）。
# 匹配规则：从长到短取第一个命中的前缀，命中后按 method 决定能力。
# 返回 None = 不需要额外能力（登录即可）。
def _required_perm(method: str, path: str) -> str | None:
    m = (method or "GET").upper()

    # 用户管理：需要 manage（已在路由内用 _require 挡了，这里再兜一层）
    if path.startswith("/api/users"):
        return "manage"

    # 分享管理：创建/删除需要 share；列表要看（viewer 也能看自己范围内）
    if path.startswith("/api/shares") or path.startswith("/api/agent/calls"):
        return "share" if m == "DELETE" else None
    if path.startswith("/api/doc/") and "/share" in path:
        return "share"

    # 上传与改元数据 / 重新解析：需要 upload
    if path == "/api/upload":
        return "upload"
    if path.startswith("/api/doc/"):
        for suffix in ("/update", "/reparse"):
            if path.endswith(suffix):
                return "upload"
        if path.endswith("/download"):
            return "download"

    # 批量操作按其动作判定（delete 请求额外要求 delete）
    if path == "/api/bulk":
        return None

    # 删除文档 / 删除合集：需要 delete
    if m == "DELETE":
        if path.startswith("/api/doc/") or path.startswith("/api/collections"):
            return "delete"

    return None


@app.middleware("http")
async def auth_and_headers(request: Request, call_next):
    path = request.url.path
    if not _is_public(path) and not _is_html_raw(path) and not _authed(request):
        # API 返回 401，页面跳登录
        if path.startswith("/api/"):
            return JSONResponse({"code": 401, "msg": "未登录", "data": None}, status_code=401)
        target = req_prefix(request) + "/login"
        if request.url.query:
            target += "?next=" + urllib.parse.quote(
                req_prefix(request) + path + "?" + request.url.query)
        else:
            target += "?next=" + urllib.parse.quote(req_prefix(request) + path)
        return RedirectResponse(target, status_code=302)

    # ---- 能力校验 ----
    # 会话用户按角色/自定义权限判定；智能体（Bearer key）与分享 token 不走这条路。
    need = _required_perm(request.method, path)
    if need and not _is_public(path) and not _is_html_raw(path):
        row = _current_user(request)
        if row is not None:
            if not users.has_perm(row, need):
                return JSONResponse(
                    {"code": 403,
                     "msg": f"需要「{users.PERM_LABEL.get(need, need)}」权限，请联系管理员",
                     "data": None},
                    status_code=403)

    resp = await call_next(request)

    # ---- 安全响应头 ----
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("X-XSS-Protection", "0")
    resp.headers.setdefault(
        "Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    # CSP：脚本只允许同源（无内联 script），样式放开 inline（SVG/style 属性较多）
    if _is_html_raw(path):
        # 这是用户上传的 HTML 原件，需要跑它自己的内联样式与脚本。
        # 真正的隔离靠 iframe 的 sandbox（不发 allow-same-origin），
        # 所以这里放开 inline 是安全的：它连父页面和 cookie 都碰不到。
        resp.headers["Content-Security-Policy"] = (
            "default-src 'none'; "
            "style-src 'unsafe-inline'; "
            "script-src 'unsafe-inline' 'unsafe-eval'; "
            "img-src data: blob:; "
            "font-src data:; "
            "object-src 'none'; base-uri 'none'; "
            "form-action 'none'; frame-ancestors 'self'")
    elif not path.startswith("/static/"):
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; worker-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "font-src 'self' data:; object-src 'none'; base-uri 'self'; "
            "frame-ancestors 'self'")
    return resp


@app.on_event("startup")
def _startup() -> None:
    """启动时确保表结构存在（新增表只需改 db.SCHEMA，无需再跑迁移脚本）。"""
    try:
        db.init()
        # 库中还没有任何用户时，用 .env 的 ADMIN_PASSWORD_HASH 引导出第一个管理员，
        # 这样从「单口令」升级上来的老部署不用手工建账号就能继续登录。
        users.ensure_bootstrap_admin()
    except Exception as e:  # 不阻塞启动：DB 暂时不可用时页面仍可打开
        print(f"[startup] db.init failed: {e}", flush=True)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

PREFIX = os.environ.get("VAULT_PREFIX", "")  # 默认空；反代会通过 X-Forwarded-Prefix 告知


def req_prefix(request) -> str:
    """优先用反向代理传来的前缀，直接访问时为空。"""
    h = (request.headers.get("x-forwarded-prefix") or "").rstrip("/")
    if h:
        return h
    return PREFIX


def out(data, code: int = 0, msg: str = ""):
    return JSONResponse({"code": code, "msg": msg, "data": data})


# ---------------- 原件直出用的短期凭证 ----------------
# iframe 没法带自定义请求头（不能塞 Authorization），
# 又不能把它加进登录白名单（等于任何人拿到 URL 就能看）。
# 所以给 iframe 单独签发一个短时效的 HMAC 凭证，绑死 doc_id。
HTML_TOKEN_TTL = 1800          # 30 分钟，够读完一篇


def _html_token(doc_id: str, ttl: int = HTML_TOKEN_TTL) -> str:
    exp = int(time.time()) + ttl
    payload = f"{doc_id}|{exp}"
    sig = hmac.new(auth.secret().encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{exp}.{sig}"


def _check_html_token(doc_id: str, tok: str) -> bool:
    if not tok or "." not in tok:
        return False
    try:
        exp_s, sig = tok.split(".", 1)
        exp = int(exp_s)
    except (ValueError, TypeError):
        return False
    if exp < time.time():
        return False
    payload = f"{doc_id}|{exp}"
    want = hmac.new(auth.secret().encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
    return hmac.compare_digest(sig, want)


# ---------------- 页面 ----------------

def _asset_ver(name: str) -> str:
    """静态资源版本号（取 mtime），用于避免旧 HTML 搭配新 JS 的缓存错配。"""
    try:
        return str(int(os.path.getmtime(os.path.join(BASE_DIR, name))))
    except OSError:
        return "0"


def _page(filename: str, request: Request) -> HTMLResponse:
    html = open(os.path.join(STATIC_DIR, filename), encoding="utf-8").read()
    html = html.replace("__PREFIX__", req_prefix(request))
    # 给 css/js 加版本号，改版后浏览器一定拿新文件
    for asset in ("static/app.css", "static/reader.css", "static/js/app.js",
                  "static/js/reader.js", "static/js/login.js", "static/js/register.js"):
        html = html.replace(asset + '"', asset + "?v=" + _asset_ver(asset) + '"')
    resp = HTMLResponse(html)
    # HTML 不缓存：避免旧页面配合新脚本导致空白
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Pragma"] = "no-cache"
    return resp


# ---------------- 登录 / 登出 ----------------

@app.api_route("/login", methods=["GET", "HEAD"], response_class=HTMLResponse)
def login_page(request: Request):
    # 已登录直接回首页，免得来回跳。
    # 用 _current_user 而不是 verify_session：后者只验签名，
    # 账号被停用后旧 Cookie 仍然“有效”，会看到登录页反复跳转。
    if _current_user(request):
        return RedirectResponse(req_prefix(request) + "/", status_code=302)
    page = _page("login.html", request)
    # 登录页不缓存，退出后按返回键不能看到
    page.headers["Cache-Control"] = "no-store"
    return page


@app.post("/api/login")
async def do_login(request: Request):
    ip = _client_ip(request)
    remain = auth.remaining_lock(ip)
    if remain > 0:
        return JSONResponse(
            {"code": 429,
             "msg": f"输错次数过多，请{auth.human_wait(remain)}后再试", "data": None},
            status_code=429)

    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body or {}
    username = str(body.get("username") or "").strip()
    pw = str(body.get("password") or "")

    row = users.by_username(username) if username else None
    ok = bool(row) and auth.verify_password(pw, row.get("password_hash") or "")
    if ok and not row.get("enabled", 1):
        return JSONResponse(
            {"code": 403, "msg": "账号已被停用，请联系管理员", "data": None},
            status_code=403)

    if not ok:
        auth.note_failure(ip)
        left = max(0, auth._FAIL_LIMIT - auth.fail_count(ip))
        msg = "用户名或密码不正确"
        if left <= 3:          # 快到上限才提醒，平时不刷这个数字
            msg += f"（还可试 {left} 次）"
        return JSONResponse({"code": 401, "msg": msg, "data": None}, status_code=401)

    auth.clear_failures(ip)
    users.touch_login(row["id"])
    token = auth.make_session(row["id"])
    resp = JSONResponse({"code": 0, "msg": "", "data": {
        "ok": True, "user": users.public_view(row)}})
    resp.set_cookie(
        auth.COOKIE_NAME, token,
        max_age=auth.SESSION_DAYS * 86400,
        httponly=True, samesite="lax", path="/",
        secure=(request.headers.get("x-forwarded-proto") or "").split(",")[0].strip() == "https",
    )
    return resp


@app.post("/api/logout")
def do_logout():
    resp = JSONResponse({"code": 0, "msg": "", "data": {"ok": True}})
    resp.delete_cookie(auth.COOKIE_NAME, path="/")
    return resp


@app.get("/api/auth/state")
def auth_state(request: Request):
    row = _current_user(request)
    return out({
        "authed": bool(row),
        "user": users.public_view(row) if row else None,
        "register_open": _register_open(),
        "needs_bootstrap": users.count() == 0,
    })


@app.get("/api/me")
def me(request: Request):
    row = _current_user(request)
    if not row:
        raise HTTPException(401, "未登录")
    return out(users.public_view(row))


@app.post("/api/me/password")
async def change_my_password(request: Request):
    """任何登录用户都能改自己的密码（需验证旧密码）。"""
    row = _current_user(request)
    if not row:
        raise HTTPException(401, "未登录")
    body = await request.json()
    old = str(body.get("old") or "")
    new = str(body.get("new") or "")
    if not auth.verify_password(old, row.get("password_hash") or ""):
        raise HTTPException(403, "原密码不正确")
    try:
        users.update(row["id"], {"password": new})
    except users.UserError as e:
        raise HTTPException(400, str(e))
    return out({"ok": True})


# ---------------- 注册 ----------------

def _register_open() -> bool:
    """是否开放注册。默认开放（佳瑞要求），可用 ALLOW_REGISTER=0 关掉。"""
    v = (os.environ.get("ALLOW_REGISTER") or "1").strip().lower()
    return v not in ("0", "false", "no", "off")


@app.api_route("/register", methods=["GET", "HEAD"], response_class=HTMLResponse)
def register_page(request: Request):
    if _current_user(request):
        return RedirectResponse(req_prefix(request) + "/", status_code=302)
    page = _page("register.html", request)
    page.headers["Cache-Control"] = "no-store"
    return page


@app.get("/api/register_state")
def register_state():
    return out({"open": _register_open(), "min_password": users.MIN_PASSWORD,
                "needs_bootstrap": users.count() == 0})


@app.post("/api/register")
async def do_register(request: Request):
    ip = _client_ip(request)
    # 注册用独立额度：和登录共用一个计数会让「刚输错几次密码」的人
    # 连注册都不让做，体验很差
    remain = auth.reg_locked(ip)
    if remain > 0:
        return JSONResponse(
            {"code": 429,
             "msg": f"注册太频繁，请{auth.human_wait(remain)}后再试", "data": None},
            status_code=429)

    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body or {}

    first_user = users.count() == 0
    if not first_user and not _register_open():
        return JSONResponse({"code": 403, "msg": "本站未开放注册", "data": None},
                            status_code=403)

    try:
        # 首个用户直接给管理员（否则新装实例没人能管理），其余一律普通用户
        role = "admin" if first_user else "user"
        row = users.create(
            str(body.get("username") or ""),
            str(body.get("password") or ""),
            role=role,
            nickname=str(body.get("nickname") or ""),
            note="首个账号，自动设为管理员" if first_user else "",
        )
    except users.ValidationError as e:
        # 格式不对（账号不是手机号/邮箱、密码太短）：用户当场能改，
        # 不计入限速，否则连改几次密码就被锁，体验很差
        return JSONResponse({"code": 400, "msg": str(e), "data": None}, status_code=400)
    except users.UserError as e:
        # 重名这类是真冲突，计入限速（防脚本枚举账号）
        auth.note_reg_failure(ip)
        return JSONResponse({"code": 400, "msg": str(e), "data": None}, status_code=400)

    auth.clear_reg_failures(ip)
    users.touch_login(row["id"])
    token = auth.make_session(row["id"])
    resp = JSONResponse({"code": 0, "msg": "", "data": {"ok": True, "user": row}})
    resp.set_cookie(
        auth.COOKIE_NAME, token,
        max_age=auth.SESSION_DAYS * 86400,
        httponly=True, samesite="lax", path="/",
        secure=(request.headers.get("x-forwarded-proto") or "").split(",")[0].strip() == "https",
    )
    return resp


# ---------------- 用户与角色管理（需 manage 权限） ----------------

@app.get("/api/users/meta")
def users_meta(request: Request):
    _require(request, "manage")
    return out(users.meta())


@app.get("/api/users")
def users_list(request: Request):
    _require(request, "manage")
    me_row = _current_user(request) or {}
    return out({"items": users.list_users(), "self_id": me_row.get("id")})


@app.post("/api/users")
async def users_create(request: Request):
    _require(request, "manage")
    body = await request.json()
    try:
        row = users.create(
            str(body.get("username") or ""),
            str(body.get("password") or ""),
            role=str(body.get("role") or users.DEFAULT_ROLE),
            perms=body.get("perms"),
            nickname=str(body.get("nickname") or ""),
            note=str(body.get("note") or ""),
        )
    except users.UserError as e:
        raise HTTPException(400, str(e))
    return out(row)


@app.post("/api/users/{user_id}/update")
async def users_update(user_id: str, request: Request):
    self_row = _require(request, "manage")
    body = await request.json()
    body["_self_id"] = self_row["id"]
    try:
        row = users.update(user_id, body)
    except users.UserError as e:
        raise HTTPException(400, str(e))
    return out(row)


@app.delete("/api/users/{user_id}")
def users_delete(user_id: str, request: Request):
    self_row = _require(request, "manage")
    try:
        users.delete(user_id, self_id=self_row["id"])
    except users.UserError as e:
        raise HTTPException(400, str(e))
    return out({"deleted": True})


_FAVICON = os.path.join(STATIC_DIR, "favicon.ico")


@app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
def favicon():
    """网站图标。没有它浏览器每次都会打一条 404，日志噪音很大。"""
    if os.path.exists(_FAVICON):
        return FileResponse(_FAVICON, media_type="image/x-icon",
                            headers={"Cache-Control": "public, max-age=604800"})
    raise HTTPException(404)


@app.api_route("/robots.txt", methods=["GET", "HEAD"], include_in_schema=False)
def robots():
    """全站禁止抓取。PUBLIC_EXACT 已放行，无需登录即可读取。"""
    return Response("User-agent: *\nDisallow: /\n", media_type="text/plain")


@app.get("/api/_swagger", response_class=HTMLResponse, include_in_schema=False)
def swagger_ui():
    """接口文档页。

    坑：FastAPI 默认把 openapi_url 原样写进页面，反代在 /docs/ 前缀下时
    浏览器会去请求 /api/openapi.json（少了 /docs），于是「Failed to load
    API definition」。这里改用相对地址 './openapi.json'，在
    /docs/api/_swagger 与 /api/_swagger 两种入口下都能正确解析。
    """
    from fastapi.openapi.docs import get_swagger_ui_html
    return get_swagger_ui_html(openapi_url="./openapi.json",
                               title="全文档 · 接口文档")


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def index(request: Request):
    return _page("index.html", request)


@app.api_route("/r/{doc_id}", methods=["GET", "HEAD"], response_class=HTMLResponse)
def reader(doc_id: str, request: Request):
    return _page("reader.html", request)


@app.get("/healthz")
def healthz():
    return {"ok": True, "docs": db.stats()["docs"],
            "db": db.health(), "storage": store.health()}


# ---------------- 文档列表 / 详情 ----------------

@app.get("/api/docs")
def list_docs(kind: str = "", family: str = "", batch: str = "", year: str = "",
              month: str = "", unfiled: int = 0, sort: str = "new",
              limit: int = 60, offset: int = 0):
    where, args = [], []
    for k, v in (("kind", kind), ("family", family), ("batch", batch), ("year", year)):
        if v:
            where.append(f"{k}=?")
            args.append(v)
    # 按月分层：时间序列专题（日报类）在专题内再按 YYYY-MM 折叠
    if month:
        where.append("substring(created_at,1,7)=?")
        args.append(month)
    if unfiled:
        where.append("(family='' OR family IS NULL)")
    sql = "SELECT * FROM docs"
    if where:
        sql += " WHERE " + " AND ".join(where)
    order = {"new": "created_at DESC", "old": "created_at ASC", "title": "title ASC",
             "size": "size DESC", "pages": "page_count DESC"}.get(sort, "created_at DESC")
    total = db.q1("SELECT COUNT(*) c FROM docs" + (" WHERE " + " AND ".join(where) if where else ""), args)
    rows = db.q("SELECT * FROM docs" + (" WHERE " + " AND ".join(where) if where else "")
                + f" ORDER BY {order} LIMIT ? OFFSET ?", args + [limit, offset])
    return out({"total": total["c"] if total else 0,
                "docs": [db.row_to_doc(r) for r in rows]})


@app.get("/api/facets")
def facets():
    return out(searcher.facets())


@app.get("/api/stats")
def stats():
    return out(db.stats())


@app.get("/api/doc/{doc_id}")
def doc_detail(doc_id: str, request: Request):
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")
    d = db.row_to_doc(row)
    try:
        d["blocks"] = json.loads(row.get("blocks") or "[]")
    except Exception:
        d["blocks"] = []
    _u = _current_user(request) or {}
    prog = db.q1("SELECT page, pct, scroll, updated_at FROM progress WHERE doc_id=? AND user_id=?",
                 (doc_id, _u.get("id") or ""))
    d["progress"] = dict(prog) if prog else {"page": 1, "pct": 0, "scroll": 0}
    d["collections"] = [c["id"] for c in db.q(
        "SELECT collection_id id FROM collection_docs WHERE doc_id=?", (doc_id,))]
    sibs = db.q("SELECT id, title, kind, created_at FROM docs WHERE family=? AND id<>? "
                "ORDER BY created_at, title", (d.get("family", ""), doc_id)) if d.get("family") else []
    d["siblings"] = [dict(s) for s in sibs]
    # HTML 原件交给 iframe 渲染，给它签一个短期凭证
    if (row.get("ext") or "").lower() in ("html", "htm"):
        d["htmlToken"] = _html_token(doc_id)
    return out(d)


@app.delete("/api/doc/{doc_id}")
def doc_delete(doc_id: str):
    ok = service.delete_doc(doc_id)
    return out({"deleted": ok})


@app.post("/api/doc/{doc_id}/update")
def doc_update(doc_id: str, payload: dict = Body(...)):
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")
    fields = ["title", "kind", "family", "batch", "doc_no", "year", "publisher", "note"]
    sets, args = [], []
    for f in fields:
        if f in payload:
            sets.append(f"{f}=?")
            args.append(str(payload[f] or ""))
    if "tags" in payload:
        tags = payload["tags"]
        if isinstance(tags, str):
            tags = [t.strip() for t in re.split(r"[,，;；]", tags) if t.strip()]
        sets.append("tags=?")
        args.append(json.dumps(tags, ensure_ascii=False))
    if sets:
        sets.append("updated_at=?")
        args.append(db.now())
        args.append(doc_id)
        db.ex(f"UPDATE docs SET {', '.join(sets)} WHERE id=?", args)
    return out(db.row_to_doc(db.doc_by_id(doc_id)))


@app.post("/api/doc/{doc_id}/reparse")
def doc_reparse(doc_id: str):
    if not db.doc_by_id(doc_id):
        raise HTTPException(404, "文档不存在")
    db.set_status(doc_id, "pending")
    service.submit_parse(doc_id)
    return out({"queued": True})


# ---------------- 上传 ----------------

@app.post("/api/upload")
async def upload(request: Request,
                 files: list[UploadFile] = File(default=[]),
                 family: str = Form(""), batch: str = Form(""),
                 tags: str = Form(""), kind: str = Form("")):
    me_row = _require(request, "upload")
    results = []
    for f in files or []:
        try:
            name = f.filename or "未命名"
            res = service.save_upload(name, f.file,
                                      {"family": family, "batch": batch, "tags": tags,
                                       "kind": kind, "owner_id": me_row["id"]})
            results.append(res)
        except Exception as e:
            results.append({"error": f"{name}: {e}"})
    return out({"files": results})


# ---------------- 检索 ----------------

@app.get("/api/search")
def search(q: str = "", kind: str = "", family: str = "", batch: str = "",
           tag: str = "", year: str = "", month: str = "", unfiled: int = 0,
           group: str = "family", sort: str = "new", mode: str = "exact",
           limit: int = 60, offset: int = 0):
    return out(searcher.search(q=q, kind=kind, family=family, batch=batch, tag=tag,
                               year=year, month=month, unfiled=unfiled, group=group,
                               sort=sort, mode=mode, limit=limit, offset=offset))


# ---------------- 阅读 ----------------

@app.get("/api/doc/{doc_id}/page/{page}")
def doc_page(doc_id: str, page: int):
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")
    r = db.q1("SELECT text FROM pages WHERE doc_id=? AND page=?", (doc_id, page))
    total = row.get("page_count") or 0
    return out({"page": page, "total": total, "text": r["text"] if r else ""})


@app.get("/api/doc/{doc_id}/text")
def doc_text(doc_id: str):
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")
    rows = db.q("SELECT page, text FROM pages WHERE doc_id=? ORDER BY page", (doc_id,))
    return out({"pages": [{"page": r["page"], "text": r["text"]} for r in rows]})


@app.api_route("/api/doc/{doc_id}/raw", methods=["GET", "HEAD"])
def doc_raw(doc_id: str, request: Request):
    """PDF 原始字节，同源直出并支持 Range。

    为什么不复用 /file 的 302 预签名直链：
    - 跨端口（7010）虽然配了 CORS，但 pdf.js 的分段请求会多一次预检；
    - 分享模式（?share=token）要能走同一条通路，预签名链没法带 token 校验；
    - 同源直出后 worker 取数无跨域风险，断点续传也天然可用。
    """
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")

    # PDF 直接给原件；Office（pptx/docx/xlsx…）给服务端转出来的 PDF，
    # 这样它们也走 pdf.js：能缩放、能选字，和 PDF 完全同一套能力。
    ext = (row.get("ext") or "").lower()
    is_preview = ext != "pdf"
    try:
        path = service.preview_pdf_path(row) if is_preview else service.local_path(row)
    except store.StorageError as e:
        raise HTTPException(e.status, str(e))
    if not path or not os.path.exists(path):
        raise HTTPException(404, "该文档暂无可预览的 PDF")

    size = os.path.getsize(path)
    mime = "application/pdf" if is_preview else (row.get("mime") or "application/octet-stream")
    if is_preview:
        # 转换结果会随原文件/转换器变化，etag 带上 mtime
        etag = '"%s-p%d"' % ((row.get("sha256") or "")[:24], int(os.stat(path).st_mtime))
    else:
        etag = '"%s"' % (row.get("sha256") or "")[:32]
    base = {
        "Accept-Ranges": "bytes",
        "ETag": etag,
        "Cache-Control": "private, max-age=3600",
    }

    # 条件请求：未变更直接 304（回看已读文档零流量）
    if (request.headers.get("if-none-match") or "") == etag:
        return Response(status_code=304, headers=base)

    rng = (request.headers.get("range") or "").strip()
    start, end = 0, size - 1
    partial = False
    if rng.startswith("bytes="):
        spec = rng[6:].split(",")[0].strip()
        s_part, _, e_part = spec.partition("-")
        try:
            if s_part:
                start = int(s_part)
                end = int(e_part) if e_part else size - 1
            else:
                n = int(e_part or 0)
                if n <= 0:
                    raise ValueError
                start = max(0, size - n)
                end = size - 1
        except ValueError:
            return Response(status_code=416,
                            headers={**base, "Content-Range": f"bytes */{size}"})
        if start > end or start >= size:
            return Response(status_code=416,
                            headers={**base, "Content-Range": f"bytes */{size}"})
        end = min(end, size - 1)
        partial = True

    length = end - start + 1
    headers = dict(base)
    headers["Content-Length"] = str(length)
    if partial:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"

    if request.method == "HEAD":
        return Response(status_code=206 if partial else 200,
                        headers=headers, media_type=mime)

    def stream(offset: int, count: int):
        with open(path, "rb") as f:
            f.seek(offset)
            left = count
            while left > 0:
                chunk = f.read(min(262144, left))
                if not chunk:
                    break
                left -= len(chunk)
                yield chunk

    return StreamingResponse(stream(start, length),
                             status_code=206 if partial else 200,
                             headers=headers, media_type=mime)


@app.get("/api/doc/{doc_id}/file")
def doc_file(doc_id: str):
    """内联预览：直接 302 到对象存储预签名直链（不占服务器带宽）。"""
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")
    try:
        url = store.presign_get(service.object_key(row["stored"]), expires=3600,
                               filename=_download_name(row),
                               content_type=row.get("mime") or "application/octet-stream",
                               inline=True)
    except store.StorageError as e:
        raise HTTPException(e.status, str(e))
    return RedirectResponse(url, status_code=302)


def _download_name(row: dict) -> str:
    """下载文件名：标题 + 原始扩展名。

    早期直接拿 title 当文件名，导出的文件没有 .pdf/.docx 后缀，
    下载下来双击打不开（系统不知道用什么程序打开）。
    """
    title = (row.get("title") or "document").strip()
    ext = (row.get("ext") or "").lower().lstrip(".")
    if not ext:
        stored = row.get("stored") or ""
        ext = stored.rsplit(".", 1)[-1].lower() if "." in stored else ""
    # 标题里已经带同后缀就别重复
    if ext and not title.lower().endswith("." + ext):
        return f"{title}.{ext}"
    return title


@app.api_route("/api/doc/{doc_id}/raw-html", methods=["GET", "HEAD"])
def doc_raw_html(doc_id: str, request: Request, t: str = ""):
    """HTML 原件的直出（给阅读器的 iframe 用）。

    认证走 URL 里的短期签名 t（iframe 带不了自定义头）：
    签名绑死 doc_id 且 30 分钟过期，拿到 URL 也只能看这一篇、且只能看一会儿。
    """
    if not _check_html_token(doc_id, t):
        raise HTTPException(401, "预览凭证无效或已过期")

    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")
    if (row.get("ext") or "").lower() not in ("html", "htm"):
        raise HTTPException(400, "该文档不是 HTML")

    try:
        path = service.local_path(row)
    except store.StorageError as e:
        raise HTTPException(e.status, str(e))
    if not path or not os.path.exists(path):
        raise HTTPException(404, "文件不存在")

    with open(path, "rb") as f:
        data = f.read()

    headers = {
        "Cache-Control": "private, max-age=300",
        "X-Content-Type-Options": "nosniff",
    }
    if request.method == "HEAD":
        return Response(status_code=200, headers=headers, media_type="text/html; charset=utf-8")
    return Response(content=data, media_type="text/html; charset=utf-8", headers=headers)


@app.get("/api/doc/{doc_id}/download")
def doc_download(doc_id: str):
    """下载：同样走预签名直链。"""
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")
    try:
        url = store.presign_get(service.object_key(row["stored"]), expires=3600,
                               filename=_download_name(row), inline=False)
    except store.StorageError as e:
        raise HTTPException(e.status, str(e))
    return RedirectResponse(url, status_code=302)


@app.get("/api/doc/{doc_id}/thumb")
def doc_thumb(doc_id: str):
    """缩略图：本地缓存优先，缺失则从对象存储拉取。"""
    p = service.local_thumb(doc_id)
    if not p:
        raise HTTPException(404, "无缩略图")
    return FileResponse(p, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=604800"})


@app.get("/api/doc/{doc_id}/render/{page}")
def doc_render(doc_id: str, page: int, w: int = Query(1400, ge=400, le=2400)):
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "不支持")

    # 图片类文档：直接回原图，「原文模式」才有意义（否则只能看 OCR 文字）
    if row.get("kind") == "image":
        data = service.image_bytes(row)
        if not data:
            raise HTTPException(404, "文件不存在")
        return Response(data, media_type=row.get("mime") or "image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})

    # PDF 直接渲染；Office 文档先转 PDF 再渲染（PPT 文本抽取意义不大，
    # 「看到原样」才有价值，转成 PDF 后可复用同一套逐页渲染）
    try:
        path = service.preview_pdf_path(row)
    except store.StorageError as e:
        raise HTTPException(e.status, str(e))
    if not path:
        raise HTTPException(404, "该格式暂不支持原文版面")
    data = parser.render_pdf_page(path, page, width=w)
    if not data:
        raise HTTPException(404, "页不存在")
    return Response(data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=86400"})


@app.post("/api/doc/{doc_id}/progress")
def save_progress(doc_id: str, request: Request, payload: dict = Body(...)):
    page = int(payload.get("page") or 1)
    pct = float(payload.get("pct") or 0)
    scroll = float(payload.get("scroll") or 0)
    # 进度按用户隔离：同一个人读同一份文档只留一条，不同人互不覆盖
    row = _current_user(request) or {}
    uid = row.get("id") or ""
    db.ex("INSERT INTO progress(user_id,doc_id,page,pct,scroll,updated_at) VALUES(?,?,?,?,?,?) "
          "ON CONFLICT(user_id,doc_id) DO UPDATE SET page=excluded.page, pct=excluded.pct, "
          "scroll=excluded.scroll, updated_at=excluded.updated_at",
          (uid, doc_id, page, pct, scroll, db.now()))
    return out({"saved": True})


@app.get("/api/progress")
def progress_list(request: Request):
    row = _current_user(request) or {}
    rows = db.q("SELECT p.*, d.title, d.kind, d.page_count, d.family, d.thumb FROM progress p "
                "JOIN docs d ON d.id=p.doc_id WHERE p.user_id=? "
                "ORDER BY p.updated_at DESC LIMIT 30", (row.get("id") or "",))
    items = []
    for r in rows:
        d = dict(r)
        d["pct"] = round(min(max(d["pct"], 0), 1) * 100)
        items.append(d)
    return out({"items": items})


# ---------------- 浏览区块 ----------------

# 书架最多平铺多少个专题。其余全部进侧栏「专题」目录（可搜索）。
# 以前这里是硬编码 LIMIT 18：专题超过 18 个，靠后的就永远不会出现在书架上，
# 而且只要有专题份数多，书架就会被拖成几千行。改成「最近更新优先 + 上限」。
HOME_FAMILY_LIMIT = 8
# 时间序列专题判据：份数够多、且跨了多个月 → 按年月折叠（日报类都是这种）
SERIES_MIN_DOCS = 20
SERIES_MIN_MONTHS = 3


@app.get("/api/home")
def home():
    st = db.stats()
    recent = [db.row_to_doc(r) for r in
              db.q("SELECT * FROM docs ORDER BY created_at DESC LIMIT 12")]
    rows = db.q("SELECT family, COUNT(*) c, MAX(created_at) latest, "
                "COUNT(DISTINCT substring(created_at,1,7)) nm "
                "FROM docs WHERE family<>'' GROUP BY family")
    fams = [{"key": r["family"], "count": r["c"], "latest": r["latest"] or "",
             "nm": r["nm"] or 0} for r in rows]
    # 排序分两档，避免「份数多但一段时间没更新」的主力专题被挤下书架：
    #   1) 大专题（份数 >= BIG_FAMILY_DOCS）优先，按最近更新排 —— 这些是主力内容，
    #      比如停更了一阵的日报，261 份也不能从书架消失
    #   2) 其余按最近更新排，填满剩余位置
    # 长期不动的零星小专题自然沉底，只在侧栏「专题」目录里出现。
    BIG_FAMILY_DOCS = 20
    fams.sort(key=lambda x: (x["latest"], x["count"]), reverse=True)
    big = [f for f in fams if f["count"] >= BIG_FAMILY_DOCS]
    small = [f for f in fams if f["count"] < BIG_FAMILY_DOCS]
    fams = (big + small)[:HOME_FAMILY_LIMIT]
    total_fams = len(big) + len(small)
    fam = fams
    # 判据两条，中一条即可：
    #   · 名字就是周期刊物（日报/周报/速递…）—— 这类天然是时间序列
    #   · 份数够多且跨了多个月
    import re as _re
    periodical = _re.compile(r"日报|周报|月报|速递|digest|daily|weekly", _re.I)
    for f in fam:
        if periodical.search(f["key"] or "") or (
                f["count"] >= SERIES_MIN_DOCS and f["nm"] >= SERIES_MIN_MONTHS):
            # 日报类专题：给出各月份份数，前端默认只展开最近一个月
            f["series"] = True
            f["months"] = [{"key": r["m"], "count": r["c"]} for r in db.q(
                "SELECT substring(created_at,1,7) m, COUNT(*) c FROM docs "
                "WHERE family=? GROUP BY 1 ORDER BY 1 DESC LIMIT 24", (f["key"],))]
        f.pop("nm", None)
        f.pop("latest", None)
    # 未归专题的文档也要在书架出现（之前 family<>'' 把它们全过滤掉了）
    orphan = db.q1("SELECT COUNT(*) c FROM docs WHERE family='' OR family IS NULL")
    if orphan and orphan["c"]:
        fam.append({"key": "", "count": orphan["c"], "orphan": True})
    prog = db.q("SELECT p.doc_id, p.page, p.pct, d.title, d.kind, d.page_count, d.thumb "
                "FROM progress p JOIN docs d ON d.id=p.doc_id "
                "ORDER BY p.updated_at DESC LIMIT 6")
    return out({"stats": st, "recent": recent, "families": fam,
                "families_total": total_fams,
                "progress": [dict(x) for x in prog]})


# ---------------- 合集 ----------------

@app.get("/api/collections")
def collections():
    rows = db.q("SELECT c.*, (SELECT COUNT(*) FROM collection_docs cd WHERE cd.collection_id=c.id) n "
                "FROM collections c ORDER BY c.created_at DESC")
    items = []
    for r in rows:
        d = dict(r)
        d["docs"] = [db.row_to_doc(x) for x in db.q(
            "SELECT d.* FROM docs d JOIN collection_docs cd ON cd.doc_id=d.id "
            "WHERE cd.collection_id=? ORDER BY cd.seq, d.created_at", (r["id"],))]
        items.append(d)
    return out({"items": items})


@app.post("/api/collections")
def collection_create(payload: dict = Body(...)):
    cid = db.new_id()
    db.ex("INSERT INTO collections(id,name,note,created_at) VALUES(?,?,?,?)",
          (cid, payload.get("name") or "未命名合集", payload.get("note", ""), db.now()))
    return out({"id": cid})


@app.post("/api/collections/{cid}/docs")
def collection_add(cid: str, payload: dict = Body(...)):
    doc_id = (payload.get("doc_id") or "").strip()
    if not db.doc_by_id(doc_id):
        raise HTTPException(404, "文档不存在")
    seq = db.q1("SELECT COALESCE(MAX(seq),0)+1 s FROM collection_docs WHERE collection_id=?", (cid,))
    # PostgreSQL 没有 INSERT OR IGNORE（那是 SQLite 语法），
    # 用 ON CONFLICT DO NOTHING 走主键 (collection_id, doc_id) 去重。
    db.ex("INSERT INTO collection_docs(collection_id,doc_id,seq) VALUES(?,?,?) "
          "ON CONFLICT (collection_id,doc_id) DO NOTHING",
          (cid, doc_id, seq["s"] if seq else 1))
    return out({"added": True})


@app.delete("/api/collections/{cid}/docs/{doc_id}")
def collection_remove(cid: str, doc_id: str):
    db.ex("DELETE FROM collection_docs WHERE collection_id=? AND doc_id=?", (cid, doc_id))
    return out({"removed": True})


@app.delete("/api/collections/{cid}")
def collection_delete(cid: str):
    db.ex("DELETE FROM collection_docs WHERE collection_id=?", (cid,))
    db.ex("DELETE FROM collections WHERE id=?", (cid,))
    return out({"deleted": True})


@app.post("/api/bulk")
def bulk(request: Request, payload: dict = Body(...)):
    ids = payload.get("ids") or []
    action = payload.get("action")
    val = payload.get("value", "")
    if not ids or action not in ("family", "batch", "tags", "delete", "collection"):
        raise HTTPException(400, "参数错误")

    # 权限必须在 handler 里按「动作」判定：
    # 中间件只能看到路径 /api/bulk，看不到 body 里的 action，
    # 所以它放行了整个端点。这里必须再查一次，否则只有 upload 权限的
    # 用户也能通过 action=delete 删库 —— 这是真实的越权。
    if action == "delete":
        _require(request, "delete")
        for i in ids:
            service.delete_doc(i)
        return out({"done": len(ids)})

    # 其余动作都是「改元数据 / 加合集」，属于上传权限范畴
    _require(request, "upload")
    if action == "collection":
        seq = db.q1("SELECT COALESCE(MAX(seq),0) s FROM collection_docs WHERE collection_id=?", (val,))
        n = 1
        for i in ids:
            db.ex("INSERT INTO collection_docs(collection_id,doc_id,seq) VALUES(?,?,?) "
                  "ON CONFLICT (collection_id,doc_id) DO NOTHING",
                  (val, i, (seq["s"] if seq else 0) + n))
            n += 1
        return out({"done": len(ids)})
    field = {"family": "family", "batch": "batch"}.get(action)
    for i in ids:
        if field:
            db.ex(f"UPDATE docs SET {field}=?, updated_at=? WHERE id=?", (val, db.now(), i))
        else:
            # 标签是追加合并，不是覆盖
            new_tags = [t.strip() for t in re.split(r"[,，;；]", str(val)) if t.strip()]
            row = db.q1("SELECT tags FROM docs WHERE id=?", (i,))
            cur = []
            if row:
                try:
                    cur = json.loads(row["tags"] or "[]")
                except Exception:
                    cur = []
            merged = list(dict.fromkeys([t for t in cur if t] + new_tags))[:12]
            db.ex("UPDATE docs SET tags=?, updated_at=? WHERE id=?",
                  (json.dumps(merged, ensure_ascii=False), db.now(), i))
    return out({"done": len(ids)})


# ---------------- 智能体接口 ----------------

def _client_ip(request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    return xff or (request.client.host if request.client else "")


def _agent_guard(request, key: str = ""):
    if not agent.check_key(request.headers, key):
        agent.log("denied", ip=_client_ip(request),
                 agent=(request.headers.get("user-agent") or "")[:80],
                 status="denied", detail=request.url.path)
        raise HTTPException(401, "API Key 无效；请在请求头带 Authorization: Bearer <key>")


def _agent_name(request) -> str:
    return (request.headers.get("x-agent-name")
            or request.headers.get("user-agent") or "")[:80]


def public_base(request) -> str:
    """对外可见的站点根地址。

    反代后面 request.base_url 会是 127.0.0.1:7020（内网），
    提示词里绝不能出现这种地址。优先用 X-Forwarded-*，其次 Host。
    """
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    if not host:
        host = (request.headers.get("host") or "").strip()
    if not proto:
        proto = "https" if request.url.scheme == "https" else "http"
    # 内网/回环地址降级为配置项
    if not host or host.startswith("127.0.0.1") or host.startswith("localhost"):
        host = os.environ.get("PUBLIC_HOST", "alldocs.tech")
    prefix = req_prefix(request)
    return f"{proto}://{host}{prefix}"


@app.get("/api/agent/ping")
def agent_ping(request: Request):
    """连通性探针（无需鉴权）。

    用途：调用方如果拿到 403/404 且文案不是本服务的（本服务鉴权失败是
    401 + 中文提示），说明请求被中间的网关/WAF/出口策略拦掉了，根本没到
    这里。浏览器直接打开这个地址，能看到 JSON 就说明链路是通的。
    """
    return out({
        "service": "all-docs",
        "ok": True,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "note": "能返回本 JSON 说明请求已到达全文档服务；若你看到的是别的错误页，拦截发生在中间层",
    })


@app.get("/api/agent/info")
def agent_info(request: Request, key: str = ""):
    """给前端展示用的元信息：接口清单 + 是否有 key（不回传 key 本身）。"""
    base = public_base(request)
    return out({
        "base": base,
        "key_set": bool(agent.api_key()),
        "endpoints": [
            {"method": "POST", "path": "/api/agent/search", "desc": "检索（结果已相关度重排）"},
            {"method": "GET", "path": "/api/agent/doc/{id}", "desc": "读全文"},
            {"method": "GET", "path": "/api/agent/doc/{id}/download", "desc": "下载原件"},
            {"method": "POST", "path": "/api/agent/upload", "desc": "上传入库"},
        ],
    })


@app.get("/api/agent/key")
def agent_key_show(request: Request):
    """返回 agent key。

    早先这里限制只能本机访问，但对使用者毫无意义——提示词接口本来就把
    key 内嵌在文本里，任何人打开接入面板都能看到。限制只会让直接访问
    本接口的人收到一个费解的 403，故放开。
    """
    return out({"key": agent.api_key()})


@app.post("/api/agent/search")
async def agent_search(request: Request, key: str = ""):
    _agent_guard(request, key)
    body = {}
    try:
        body = await request.json()
    except Exception:
        pass
    q = str(body.get("q") or "").strip()
    limit = min(int(body.get("limit") or 10), 50)
    mode = str(body.get("mode") or "exact")
    family = str(body.get("family") or "")
    kind = str(body.get("kind") or "")
    t0 = time.time()
    r = searcher.search(q=q, family=family, kind=kind, mode=mode, limit=limit, group="")
    ms = int((time.time() - t0) * 1000)
    docs = [{
        "id": d["id"], "title": d["title"], "kind": d.get("kind"),
        "family": d.get("family"), "page_count": d.get("page_count"),
        "size": d.get("size"), "created_at": d.get("created_at"),
        "hit_count": d.get("hit_count"), "hit_pages": (d.get("hit_pages") or [])[:12],
        "score": round(float(d.get("score") or 0), 3),
        "snippet": (d.get("snippet") or "")[:500],
        "snippet_page": d.get("snippet_page"),
    } for d in (r.get("docs") or [])]
    agent.log("search", query=q, results=len(docs), ms=ms,
              agent=_agent_name(request), ip=_client_ip(request),
              detail=f"mode={mode} limit={limit}")
    return out({"q": q, "total": r.get("total", 0), "ms": ms,
                "terms": r.get("terms") or [], "docs": docs})


@app.get("/api/agent/doc/{doc_id}")
def agent_doc(doc_id: str, request: Request, key: str = ""):
    _agent_guard(request, key)
    row = db.doc_by_id(doc_id)
    if not row:
        agent.log("read", doc_id=doc_id, status="404",
                  agent=_agent_name(request), ip=_client_ip(request))
        raise HTTPException(404, "文档不存在")
    d = db.row_to_doc(row)
    pages = [{"page": p["page"], "text": p["text"]}
             for p in db.q("SELECT page, text FROM pages WHERE doc_id=? ORDER BY page", (doc_id,))]
    blocks = []
    try:
        blocks = json.loads(row.get("blocks") or "[]")
    except Exception:
        pass
    agent.log("read", doc_id=doc_id, results=len(pages),
              agent=_agent_name(request), ip=_client_ip(request), detail=d.get("title", "")[:80])
    return out({
        "id": d["id"], "title": d["title"], "kind": d.get("kind"),
        "family": d.get("family"), "batch": d.get("batch"), "tags": d.get("tags"),
        "page_count": d.get("page_count"), "size": d.get("size"),
        # status: pending / parsing / ready / failed
        # 调用方据此判断解析是否已完成（刚上传时可能还没切完页）
        "status": d.get("status") or "",
        "summary": d.get("summary") or "", "pages": pages, "blocks": blocks,
        "download": f"/api/agent/doc/{doc_id}/download",
    })


@app.get("/api/agent/doc/{doc_id}/download")
def agent_download(doc_id: str, request: Request, key: str = "", redirect: int = 0):
    """下载原件。

    默认「流式直出」（本服务直接把字节吐出来），不 302 到对象存储：
    很多调用方（企业网关/agent 平台）只放行 443，而预签名直链在 7010 上，
    跳过去会被中间层拦掉。redirect=1 时才回退到 302（省服务器带宽）。
    """
    _agent_guard(request, key)
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")

    agent.log("download", doc_id=doc_id, agent=_agent_name(request),
              ip=_client_ip(request), detail=row.get("title", "")[:80])

    if redirect:
        try:
            url = store.presign_get(service.object_key(row["stored"]), expires=3600,
                                    filename=row["title"],
                                    content_type=row.get("mime") or "application/octet-stream",
                                    inline=False)
        except store.StorageError as e:
            raise HTTPException(e.status, str(e))
        return RedirectResponse(url, status_code=302)

    try:
        path = service.local_path(row)
    except store.StorageError as e:
        raise HTTPException(e.status, str(e))

    ext = (row.get("ext") or "").lower()
    # mime 兜底：早期迁移进来的记录 mime 存的是 application/octet-stream，
    # 直接透传给调用方会让它认不出文件类型，这里按扩展名重新推断。
    ctype = row.get("mime") or ""
    if not ctype or ctype == "application/octet-stream":
        ctype = parser.MIME_BY_EXT.get(ext, ctype or "application/octet-stream")
    filename = f'{(row.get("title") or "document")}.{ext}' if ext else (row.get("title") or "document")
    # 文件名可能含中文/空格，用 RFC 5987 编码，避免 header 报错
    quoted = urllib.parse.quote(filename)
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
        "Cache-Control": "private, max-age=0",
    }
    return FileResponse(path, media_type=ctype, headers=headers)


@app.post("/api/agent/upload")
async def agent_upload(request: Request, files: list[UploadFile] = File(default=[]),
                       family: str = Form(""), batch: str = Form(""),
                       tags: str = Form(""), kind: str = Form(""), key: str = ""):
    _agent_guard(request, key)
    results = []
    for f in files or []:
        name = f.filename or "未命名"
        try:
            res = service.save_upload(name, f.file,
                                      {"family": family, "batch": batch,
                                       "tags": tags, "kind": kind})
            results.append(res)
            agent.log("upload", doc_id=res.get("id", ""), agent=_agent_name(request),
                      ip=_client_ip(request), status="dup" if res.get("duplicate") else "ok",
                      detail=name[:80])
        except Exception as e:
            results.append({"error": f"{name}: {e}"})
            agent.log("upload", agent=_agent_name(request), ip=_client_ip(request),
                      status="error", detail=f"{name[:40]}: {e}"[:200])
    return out({"files": results})


@app.get("/api/agent/calls")
def agent_calls(limit: int = 50):
    return out(agent.recent(limit))


@app.delete("/api/agent/calls")
def agent_calls_clear():
    agent.clear()
    return out({"ok": True})


@app.get("/api/agent/prompt")
def agent_prompt(request: Request):
    base = public_base(request)
    return out({"prompt": agent.instruction(base), "base": base})


# ---------------- 分享 ----------------

@app.post("/api/doc/{doc_id}/share")
def share_create(doc_id: str, request: Request, payload: dict = Body(default={})):
    me_row = _require(request, "share")
    try:
        r = share.create(
            doc_id,
            days=int(payload.get("days") or 0),
            password=(payload.get("password") or "").strip(),
            max_downloads=int(payload.get("max_downloads") or 0),
            note=(payload.get("note") or "").strip()[:200],
            created_by=me_row["id"],
        )
    except ValueError as e:
        raise HTTPException(404, str(e))
    return out(r)


@app.get("/api/doc/{doc_id}/shares")
def share_list_for_doc(doc_id: str):
    return out({"items": share.list_for_doc(doc_id)})


@app.get("/api/shares")
def share_list():
    return out({"items": share.list_all()})


@app.delete("/api/shares/{sid}")
def share_revoke(sid: str):
    if not share.revoke(sid):
        raise HTTPException(404, "分享不存在")
    return out({"revoked": True})


@app.get("/s/{token}", response_class=HTMLResponse)
def share_page(token: str, request: Request):
    """分享落地页：需要密码时先显示输入框，否则直接重定向到文件。"""
    row = share.get_by_token(token)
    html = open(os.path.join(STATIC_DIR, "share.html"), encoding="utf-8").read()
    html = html.replace("__PREFIX__", req_prefix(request)).replace("__TOKEN__", token)
    resp = HTMLResponse(html)
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/s/{token}/view", response_class=HTMLResponse)
def share_view(token: str, request: Request):
    """分享链接的「浏览」入口：复用阅读页，但不需要登录。

    不把 token 塞进 /r/{id} 的路径里，是因为那样还得为它单独开口子；
    放在 /s/ 前缀下天然属于公开路径，且能明确绑定到这一份文档。
    """
    row = share.get_by_token(token)
    if not row or share.is_expired(row):
        raise HTTPException(410, "链接不存在或已失效")
    if row["password_hash"]:
        # 有密码的先回落地页（那边有密码框），验证后再跳到这里
        return RedirectResponse(f"{req_prefix(request)}/s/{token}", status_code=302)
    doc = db.doc_by_id(row["doc_id"])
    if not doc:
        raise HTTPException(404, "文档已被删除")

    html = open(os.path.join(STATIC_DIR, "reader.html"), encoding="utf-8").read()
    html = html.replace("__PREFIX__", req_prefix(request))
    html = html.replace('data-prefix="' + req_prefix(request) + '"',
                        'data-prefix="' + req_prefix(request) + '"'
                        ' data-share="' + token + '"'
                        ' data-doc="' + row["doc_id"] + '"', 1)
    for asset in ("static/reader.css", "static/js/reader.js"):
        html = html.replace(asset + '"', asset + "?v=" + _asset_ver(asset) + '"')
    resp = HTMLResponse(html)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/api/s/{token}")
def share_info(token: str):
    row = share.get_by_token(token)
    if not row:
        raise HTTPException(404, "链接不存在或已失效")
    doc = db.doc_by_id(row["doc_id"])
    return out({
        "token": token,
        "exists": True,
        "expired": share.is_expired(row),
        "has_password": bool(row["password_hash"]),
        "max_downloads": row["max_downloads"],
        "downloads": row["downloads"],
        "note": row["note"],
        "expires_at": row["expires_at"].isoformat() if row["expires_at"] else None,
        "permanent": row["expires_at"] is None,
        "doc": {
            "id": doc["id"], "title": doc["title"], "kind": doc["kind"],
            "size": doc["size"], "page_count": doc["page_count"],
            "ext": doc["ext"], "created_at": doc["created_at"],
        } if doc else None,
    })


@app.post("/api/s/{token}/verify")
def share_verify(token: str, payload: dict = Body(default={})):
    """校验密码并返回下载直链。"""
    row, err = share.check_access(token, (payload.get("password") or "").strip())
    if err:
        raise HTTPException(403 if "密码" in err else 410, err)
    try:
        url = share.download_url(row)
        pv = share.preview_url(row)
    except ValueError as e:
        raise HTTPException(404, str(e))
    except store.StorageError as e:
        raise HTTPException(e.status, str(e))
    return out({"download": url, "preview": pv})


@app.get("/api/s/{token}/download")
def share_download(token: str, password: str = Query("")):
    """无密码分享可直接跳转下载。"""
    row, err = share.check_access(token, password)
    if err:
        raise HTTPException(403 if "密码" in err else 410, err)
    share.tally(token)
    try:
        return RedirectResponse(share.download_url(row), status_code=302)
    except Exception as e:
        raise HTTPException(502, str(e))

