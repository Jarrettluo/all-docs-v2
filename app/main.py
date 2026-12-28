"""FastAPI 应用：文档库 API + 阅读页 + 静态前端。"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import re
import tempfile
import time
import urllib.parse
import zipfile
from typing import Optional

from fastapi import Body, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               RedirectResponse, Response, StreamingResponse)
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import (agent, audit, auth, db, families, hot, i18n, parse as parser,
               ratelimit, search as searcher, searchlog, service, settings, share,
               store, tasks, timeutil, tokens, users)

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
    # PWA：未登录也要能装到主屏幕，manifest 与 sw 必须公开
    "/manifest.webmanifest", "/sw.js", "/offline",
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


def _share_allows(request: Request, doc_id: str) -> bool:
    """这个请求带的 share token 是否有权读 doc_id 这一份。

    单文档分享只认它自己；专题分享认专题下全部文档（分享的是「压缩包」，
    包里的每一份都能单独打开）。包外的文档一律不行。

    【安全】必须同时校验访问凭证（密码通过的 cookie），
    只校验 token 存在是不够的 —— 那样任何拿到链接的人都能
    /api/doc/{id}/page/1?share={token} 直接把全文读走，密码形同虚设。
    （2026-12-22 实测确认过这个绕过，已修。）
    """
    tok = (request.query_params.get("share") or "").strip()
    if not tok or not doc_id:
        return False
    row = share.get_by_token(tok)
    if not row or share.is_expired(row) or int(row.get("revoked") or 0) == 1:
        return False
    # 有密码的分享：必须已经通过 verify（凭证由 /api/s/{token}/verify 种下）
    if row.get("password_hash"):
        if not share.check_access_value(tok, request.cookies.get(share.cookie_name(tok), "")):
            return False
    return share.allows_doc(dict(row), doc_id)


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
        raise HTTPException(403, i18n.tr("需要「{perm}」权限").replace("{perm}", i18n.tr(users.PERM_LABEL.get(perm, perm))))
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
            if allowed and _share_allows(request, doc_id):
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

    # 删除走「归属优先」而不是全局权限位。
    #
    # 原来的规则是「有 delete 权限 = 能删文档」，且 delete 只给管理员，
    # 结果普通用户连自己刚传错的文件都删不掉 —— 回收站对他们等于不存在。
    # 主流文档系统都是「自己的东西自己管，删别人的才要特权」。
    #
    # 所以这里不再拦 DELETE /api/doc|collections，
    # 由 handler 里的 _own_doc / _own_collection 判断：
    # 本人的文档放行，别人的要求 delete 权限。
    #
    # 回收站的恢复/彻底删除同理（都在 handler 里判归属）。

    return None


@app.middleware("http")
async def auth_and_headers(request: Request, call_next):
    path = request.url.path

    # ---- 界面语言与时区 ----
    # 优先级：登录用户自己的设置 → 请求头 → 默认。
    # 必须在任何会产出文案的代码之前定下来（包括下面的 401/429/403）。
    try:
        _row = _current_user(request)
        _lang = i18n.resolve_lang(request.headers.get("accept-language", ""),
                                  (_row or {}).get("lang", ""),
                                  request.cookies.get(i18n.COOKIE_NAME, ""))
        i18n.set_lang(_lang)
        _tz = (_row or {}).get("tz", "") or (request.headers.get("x-timezone", "") or "")
        timeutil.set_request_tz(_tz)
    except Exception:
        i18n.set_lang(i18n.DEFAULT_LANG)
        timeutil.set_request_tz(None)

    # ---- 限流 ----
    # 放在认证之前：未登录的洪水同样要挡，否则打满进程就没法登录了。
    allowed, _left, wait = ratelimit.check(request)
    if not allowed:
        return JSONResponse(
            {"code": 429, "msg": i18n.tr("请求太频繁，请 {wait} 秒后再试").replace("{wait}", str(wait)), "data": None},
            status_code=429, headers={"Retry-After": str(wait)})

    if not _is_public(path) and not _is_html_raw(path) and not _authed(request):
        # API 返回 401，页面跳登录
        if path.startswith("/api/"):
            return JSONResponse({"code": 401, "msg": i18n.tr("未登录"), "data": None}, status_code=401)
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
                     "msg": i18n.tr("需要「{perm}」权限，请联系管理员").replace("{perm}", i18n.tr(users.PERM_LABEL.get(need, need))),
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

    # 重启后重新排队「卡住」的解析任务。
    #
    # 为什么必须有：解析任务放在进程内的 ThreadPoolExecutor 里，
    # 没有任何持久化。服务一重启（改代码、机器重启、OOM），
    # 正在解析的那份就被杀掉，status 永远停在 parsing ——
    # 前端一直显示「解析中」，用户以为卡住了，其实任务早没了。
    # （2026-12-22 实测：一份 md 文档因为部署重启卡在 parsing 两小时。）
    #
    # 判据：parsing 是进程内的瞬时状态，启动那一刻不可能有任务真在跑，
    # 所以所有 parsing 一律视为遗留。pending 同理（还没开始就丢了）。
    # 只重排有限数量，避免异常情况下一次刷出上千个任务把机器打满。
    try:
        stuck = db.q(
            "SELECT id FROM docs WHERE status IN ('parsing','pending') "
            "AND COALESCE(deleted_at,'')='' LIMIT 200")
        if stuck:
            for r in stuck:
                db.set_status(r["id"], "pending")
                service.submit_parse(r["id"])
            print(f"[startup] 重新排队 {len(stuck)} 个遗留解析任务", flush=True)
    except Exception as e:
        print(f"[startup] 遗留任务重排失败: {e}", flush=True)

    # 进程内定时任务（回收站/审计过期清理）。启动后先等 90 秒再开始扫，
    # 别和上面这些启动动作抢连接。参数在系统管理页能改（存 app_settings）。
    try:
        tasks.start()
    except Exception as e:
        print(f"[startup] 定时任务启动失败: {e}", flush=True)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

PREFIX = os.environ.get("VAULT_PREFIX", "")  # 默认空；反代会通过 X-Forwarded-Prefix 告知


def req_prefix(request) -> str:
    """优先用反向代理传来的前缀，直接访问时为空。"""
    h = (request.headers.get("x-forwarded-prefix") or "").rstrip("/")
    if h:
        return h
    return PREFIX


@app.exception_handler(StarletteHTTPException)
async def _http_exception(request: Request, exc: StarletteHTTPException):
    """把 HTTPException 的 detail 统一翻成当前请求的语言。

    之前每处 raise 都自己写中文，这里在出口处统一翻，新增的报错不用再记。
    """
    detail = exc.detail
    if isinstance(detail, str):
        detail = i18n.tr(detail)
    return JSONResponse({"detail": detail}, status_code=exc.status_code,
                        headers=getattr(exc, "headers", None))


def out(data, code: int = 0, msg: str = ""):
    return JSONResponse({"code": code, "msg": i18n.tr(msg) if msg else "", "data": data})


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


# PWA 注入：所有页面统一加 manifest 与 Service Worker 注册。
#
# 为什么放这里而不是每个 html 各写一遍：漏一个页面就少一个可安装入口，
# 而且以后新增页面也不会忘。注册脚本内联进 HTML（CSP 里
# script-src 'self' 不允许内联 script）—— 所以改成从 /static/js/pwa.js 加载。
_PWA_HEAD = (
    '<link rel="manifest" href="__PREFIX__/manifest.webmanifest">\n'
    '<link rel="apple-touch-icon" href="__PREFIX__/static/icon-192.png">\n'
    '<meta name="apple-mobile-web-app-capable" content="yes">\n'
    '<meta name="apple-mobile-web-app-title" content="全文档">\n'
    '<script src="__PREFIX__/static/js/pwa.js" defer></script>\n'
)


def _i18n_head(lang: str) -> str:
    """当前语言的词表 + 运行时（必须在页面脚本之前加载，T()/TF() 才可用）。"""
    out_html = ""
    if lang and lang != i18n.DEFAULT_LANG:
        out_html += '<script src="__PREFIX__/static/js/i18n.%s.js"></script>\n' % lang
    out_html += '<script src="__PREFIX__/static/js/i18n.js"></script>\n'
    return out_html


def _localize(html: str, request: Request) -> str:
    """静态页统一处理：<html lang>、服务端翻译、i18n 脚本注入。"""
    lang = i18n.current_lang()
    html = html.replace('<html lang="zh-CN"', '<html lang="%s"' % lang)
    if lang != i18n.DEFAULT_LANG:
        html = i18n.translate_html(html)
    if "</head>" in html:
        inject = (_i18n_head(lang) + _PWA_HEAD).replace("__PREFIX__", req_prefix(request))
        html = html.replace("</head>", inject + "</head>", 1)
    return html


def _page(filename: str, request: Request) -> HTMLResponse:
    html = open(os.path.join(STATIC_DIR, filename), encoding="utf-8").read()
    html = _localize(html, request)
    html = html.replace("__PREFIX__", req_prefix(request))
    # 给 css/js 加版本号，改版后浏览器一定拿新文件
    for asset in ("static/app.css", "static/reader.css", "static/admin.css",
                  "static/js/boot.js", "static/js/app.js", "static/js/reader.js",
                  "static/js/login.js", "static/js/register.js",
                  "static/js/admin.js", "static/js/pwa.js",
                  "static/js/i18n.js",
                  "static/js/i18n.%s.js" % i18n.current_lang()):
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
             "msg": i18n.tr("输错次数过多，请{wait}后再试").replace("{wait}", auth.human_wait(remain)), "data": None},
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
            {"code": 403, "msg": i18n.tr("账号已被停用，请联系管理员"), "data": None},
            status_code=403)

    if not ok:
        auth.note_failure(ip)
        audit.log(audit.LOGIN_FAIL, username=username, ip=ip,
                  ua=(request.headers.get("user-agent") or "")[:200],
                  detail="账号不存在" if not row else "密码错误")
        left = max(0, auth._FAIL_LIMIT - auth.fail_count(ip))
        msg = "用户名或密码不正确"
        if left <= 3:          # 快到上限才提醒，平时不刷这个数字
            msg = i18n.tr("用户名或密码不正确（还可试 {0} 次）").replace("{0}", str(left))
        else:
            msg = i18n.tr(msg)
        return JSONResponse({"code": 401, "msg": msg, "data": None}, status_code=401)

    auth.clear_failures(ip)
    users.touch_login(row["id"])
    audit.log(audit.LOGIN, user_row=row, ip=ip,
              ua=(request.headers.get("user-agent") or "")[:200])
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
def do_logout(request: Request):
    me_row = _current_user(request)
    if me_row:
        audit.log(audit.LOGOUT, user_row=me_row, ip=_client_ip(request))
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
    d = users.public_view(row)
    # 权限名（view/download/upload…）要给人看的中文标签。
    # 只返回 key 的话，账号页会显示「view、download、upload」——
    # 中英混排还看不懂。标签表本来就有一份，直接带上不用前端再抄一遍。
    d["perm_labels"] = i18n.tr_all(users.PERM_LABEL)
    return out(d)


# ---------------- 我的 ----------------
#
# 为什么单独开一组接口而不是复用 /api/docs：
# 那组接口是「看全部文档」，没有归属概念（409 份存量文档 owner_id 全空，
# 按 owner 过滤会得到 0 条）。这里三个列表各自有自己的语义与排序：
#   · 我的上传 → 我传的，按上传时间倒序
#   · 我的分享 → 我发的外链，按创建时间倒序，带访问次数
#   · 我的阅读 → 我读过的，按阅读时间倒序

@app.get("/api/me/overview")
def me_overview(request: Request):
    row = _current_user(request)
    if not row:
        raise HTTPException(401, "未登录")
    uid = row["id"]

    up = db.q1(f"SELECT COUNT(*) c, COALESCE(SUM(size),0) s FROM docs "
               f"WHERE owner_id=? AND {db.ALIVE}", (uid,))
    sh = db.q1("SELECT COUNT(*) c FROM shares WHERE created_by=? AND COALESCE(revoked,0)=0",
               (uid,))
    rd = db.q1("SELECT COUNT(*) c FROM progress WHERE user_id=?", (uid,))
    co = db.q1("SELECT COUNT(*) c FROM collections WHERE user_id=?", (uid,))
    # 未归属的存量文档数：给管理员一个「认领」入口，
    # 否则 409 份历史文档永远不属于任何人，「我的上传」看着像坏了
    orphan = db.q1(f"SELECT COUNT(*) c FROM docs WHERE COALESCE(owner_id,'')='' AND {db.ALIVE}")

    return out({
        "stats": {
            "uploads": int(up["c"]) if up else 0,
            "bytes": int(up["s"]) if up else 0,
            "shares": int(sh["c"]) if sh else 0,
            "reading": int(rd["c"]) if rd else 0,
            "collections": int(co["c"]) if co else 0,
        },
        "orphan": int(orphan["c"]) if orphan else 0,
        "can_claim": users.has_perm(row, "manage"),
        "user": users.public_view(row),
    })


@app.get("/api/me/docs")
def me_docs(request: Request, limit: int = 40, offset: int = 0):
    """我上传的文档。"""
    row = _current_user(request)
    if not row:
        raise HTTPException(401, "未登录")
    uid = row["id"]
    total = db.q1(f"SELECT COUNT(*) c FROM docs WHERE owner_id=? AND {db.ALIVE}", (uid,))
    rows = db.q(
        f"SELECT d.*, f.name AS family_name FROM docs d "
        f"LEFT JOIN families f ON f.id = d.family_id "
        f"WHERE d.owner_id=? AND {db.ALIVE} "
        f"ORDER BY d.created_at DESC LIMIT ? OFFSET ?",
        (uid, min(limit, 200), offset))
    return out({"total": int(total["c"]) if total else 0,
                "docs": [db.row_to_doc(r) for r in rows]})


@app.get("/api/me/reading")
def me_reading(request: Request, limit: int = 30, offset: int = 0):
    """我读过的（按阅读时间倒序）。"""
    row = _current_user(request)
    if not row:
        raise HTTPException(401, "未登录")
    uid = row["id"]
    # JOIN docs 必须带 ALIVE：已删文档不该出现在「我读过的」里
    total = db.q1(f"SELECT COUNT(*) c FROM progress p JOIN docs d ON d.id=p.doc_id "
                  f"WHERE p.user_id=? AND {db.ALIVE}", (uid,))
    rows = db.q(
        f"SELECT p.doc_id, p.page, p.pct, p.updated_at, "
        f"d.title, d.ext, d.kind, d.page_count, d.thumb, d.family_id, f.name AS family_name "
        f"FROM progress p JOIN docs d ON d.id=p.doc_id "
        f"LEFT JOIN families f ON f.id=d.family_id "
        f"WHERE p.user_id=? AND {db.ALIVE} "
        f"ORDER BY p.updated_at DESC LIMIT ? OFFSET ?",
        (uid, min(limit, 200), offset))
    items = []
    for r in rows:
        d = dict(r)
        d["display_title"] = db._with_ext(d.get("title") or "", d.get("ext") or "")
        d["pct"] = round(min(max(float(d.get("pct") or 0), 0), 1) * 100)
        items.append(d)
    return out({"total": int(total["c"]) if total else 0, "items": items})


@app.get("/api/me/shares")
def me_shares(request: Request, limit: int = 40):
    """我创建的分享（带访问次数）。"""
    row = _current_user(request)
    if not row:
        raise HTTPException(401, "未登录")
    items = share.list_all(limit=min(limit, 200), created_by=row["id"])
    # 把「访问了几次」补上：列表页要显示这个，但 list_all 为了轻量没查
    for it in items:
        try:
            v = db.q1("SELECT COUNT(*) c FROM share_visits WHERE share_id=?", (it["id"],))
            it["visits"] = int(v["c"]) if v else 0
        except Exception:
            it["visits"] = 0
    return out({"items": items})


@app.post("/api/me/claim-orphans")
def me_claim_orphans(request: Request):
    """把无归属的存量文档认领到自己名下（仅管理员）。

    v1 迁移来的 409 份文档 owner_id 全是空 —— 它们既不出现在任何人的
    「我的上传」里，也没人能通过「归属优先」的规则管理它们。
    与其让管理员逐份改，不如给一个明确的一次性动作。
    这是不可逆的批量写，所以只给 manage 权限，且记审计。
    """
    row = _require(request, "manage")
    n = db.q1(f"SELECT COUNT(*) c FROM docs WHERE COALESCE(owner_id,'')='' AND {db.ALIVE}")
    count = int(n["c"]) if n else 0
    if count:
        db.ex(f"UPDATE docs SET owner_id=? WHERE COALESCE(owner_id,'')='' AND {db.ALIVE}",
              (row["id"],))
        audit.log(audit.UPDATE, user_row=row, target_type="doc", target_id="",
                  target_name="存量文档", ip=_client_ip(request),
                  detail=f"认领无归属文档 {count} 份")
    return out({"claimed": count})


@app.post("/api/me/prefs")
async def save_my_prefs(request: Request):
    """保存界面语言与时区（空串 = 跟随浏览器）。

    登录用户的设置存 users 表，下一次请求起所有接口和页面都按它来。
    """
    row = _current_user(request)
    if not row:
        raise HTTPException(401, "未登录")
    body = await request.json()
    payload: dict = {}
    if "lang" in body:
        payload["lang"] = body.get("lang") or ""
    if "tz" in body:
        payload["tz"] = body.get("tz") or ""
    try:
        updated = users.update(row["id"], payload)
    except users.UserError as e:
        raise HTTPException(400, str(e))
    return out(updated)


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
    audit.log(audit.USER_UPDATE, user_row=row, target_type="user",
              target_id=row["id"], target_name=row.get("username", ""),
              ip=_client_ip(request), detail="修改自己的密码")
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
             "msg": i18n.tr("注册太频繁，请{wait}后再试").replace("{wait}", auth.human_wait(remain)), "data": None},
            status_code=429)

    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body or {}

    first_user = users.count() == 0
    if not first_user and not _register_open():
        return JSONResponse({"code": 403, "msg": i18n.tr("本站未开放注册"), "data": None},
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
        return JSONResponse({"code": 400, "msg": i18n.tr(str(e)), "data": None}, status_code=400)
    except users.UserError as e:
        # 重名这类是真冲突，计入限速（防脚本枚举账号）
        auth.note_reg_failure(ip)
        return JSONResponse({"code": 400, "msg": i18n.tr(str(e)), "data": None}, status_code=400)

    auth.clear_reg_failures(ip)
    users.touch_login(row["id"])
    audit.log(audit.REGISTER, user_row=row, ip=ip,
              ua=(request.headers.get("user-agent") or "")[:200],
              detail="首个账号，自动设为管理员" if first_user else "")
    token = auth.make_session(row["id"])
    resp = JSONResponse({"code": 0, "msg": "", "data": {"ok": True, "user": row}})
    resp.set_cookie(
        auth.COOKIE_NAME, token,
        max_age=auth.SESSION_DAYS * 86400,
        httponly=True, samesite="lax", path="/",
        secure=(request.headers.get("x-forwarded-proto") or "").split(",")[0].strip() == "https",
    )
    return resp


# ---------------- 系统管理：文档管理（需 manage） ----------------

@app.get("/api/admin/docs")
def admin_docs(request: Request, q: str = "", kind: str = "", family: str = "",
               status: str = "", ocr: str = "", owner: str = "", sort: str = "new",
               limit: int = 50, offset: int = 0):
    """文档管理列表：能看到所有文档的全部属性。

    与 /api/docs 的区别：那个是「给人看书架」的（带缩略图、分组、收藏），
    这个是「给管理员治理」的 —— 带 owner 用户名、状态、OCR 标记、
    失败原因，并且可以按这些条件筛。
    """
    _require(request, "manage")

    where, args = [], []
    if kind:
        where.append("d.kind=%s"); args.append(kind)
    if family:
        where.append("d.family=%s"); args.append(family)
    if status:
        where.append("d.status=%s"); args.append(status)
    if ocr == "1":
        where.append("COALESCE(d.ocr,0)=1")
    elif ocr == "0":
        where.append("COALESCE(d.ocr,0)=0")
    if owner:
        if owner == "__none__":
            where.append("COALESCE(d.owner_id,'')=''")
        else:
            where.append("d.owner_id=%s"); args.append(owner)
    if q:
        where.append("(d.title ILIKE %s OR d.family ILIKE %s OR d.doc_no ILIKE %s)")
        like = f"%{q}%"; args.extend([like, like, like])

    # 默认只看存活文档；回收站的内容在 /api/trash 里单独管理
    where.append(f"COALESCE(d.deleted_at,'')=''")

    cond = (" WHERE " + " AND ".join(where)) if where else ""
    order = {"new": "d.created_at DESC", "old": "d.created_at ASC",
             "title": "d.title ASC", "size": "d.size DESC",
             "pages": "d.page_count DESC"}.get(sort, "d.created_at DESC")

    total = db.q1("SELECT COUNT(*) c FROM docs d" + cond, args) or {"c": 0}
    rows = db.q(
        "SELECT d.*, u.username AS owner_name, u.nickname AS owner_nick "
        "FROM docs d LEFT JOIN users u ON u.id=d.owner_id" + cond +
        f" ORDER BY {order} LIMIT %s OFFSET %s", args + [limit, offset])

    items = []
    for r in rows:
        d = db.row_to_doc(dict(r))
        d["owner_name"] = r.get("owner_nick") or r.get("owner_name") or ""
        # 状态失败时把原因带上，管理员一眼能看出是哪类文件解析不了
        d["error"] = (r.get("error") or "")[:300]
        items.append(d)

    return out({"items": items, "total": int(total["c"]),
                "limit": limit, "offset": offset,
                "kinds": [{"key": r["kind"], "count": r["c"]} for r in
                          db.q(f"SELECT kind, COUNT(*) c FROM docs WHERE {db.ALIVE} "
                               "GROUP BY kind ORDER BY c DESC")],
                "statuses": [{"key": r["status"] or "", "count": r["c"]} for r in
                             db.q(f"SELECT status, COUNT(*) c FROM docs WHERE {db.ALIVE} "
                                  "GROUP BY status ORDER BY c DESC")],
                # 专题枚举：编辑文档时「专题」要从这里选，不能再自由输入
                # （自由输入会造出「docs.family 有名字但没有对应专题」的孤儿）
                "families": [{"id": f["id"], "name": f["name"], "count": f["count"]}
                             for f in families.list_all(include_archived=True, admin=True)]})


@app.post("/api/admin/doc/{doc_id}/patch")
async def admin_doc_patch(doc_id: str, request: Request):
    """改文档的任意属性（含 OCR 标记、状态）。

    比 /api/doc/{id}/update 更宽：那个只给改元数据，
    这个还能改 owner（转移归属）、ocr 标记、强制重置状态。
    """
    me_row = _require(request, "manage")
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")

    body = await request.json()

    # 专题走实体绑定（families 表 + docs.family_id），不当普通文本字段处理。
    # 以前这里 editable 里有 "family"，管理员改一个字就能造出孤儿：
    # docs.family 叫 X，但 families 里没有 X —— 这份文档在专题页与侧栏都看不到。
    fam_target = None
    if "family_id" in body:
        fam_target = str(body.get("family_id") or "").strip()
    elif "family" in body:
        want = str(body.get("family") or "").strip()
        if not want:
            fam_target = ""
        else:
            hit = families.by_name(want) or families.raw(want)
            if not hit:
                raise HTTPException(
                    400, f"专题「{want}」不存在。请先到「专题」分页创建，或从下拉里选一个已有专题。")
            fam_target = hit["id"]
    if fam_target is not None:
        try:
            families.bind(doc_id, fam_target)
        except families.FamilyError as e:
            raise HTTPException(400, str(e))

    editable = ["title", "kind", "batch", "doc_no", "year",
                "publisher", "note", "owner_id", "status", "error"]
    sets, args, changed = [], [], []
    for f in editable:
        if f in body:
            sets.append(f"{f}=?")
            args.append(str(body[f] or ""))
            changed.append(f)
    if "ocr" in body:
        sets.append("ocr=?")
        args.append(1 if body["ocr"] else 0)
        changed.append("ocr")
    if "tags" in body:
        tags = body["tags"]
        if isinstance(tags, str):
            tags = [t.strip() for t in re.split(r"[,，;；]", tags) if t.strip()]
        sets.append("tags=?")
        args.append(json.dumps(tags, ensure_ascii=False))
        changed.append("tags")
    if fam_target is not None:
        changed.append("family")

    if not sets and fam_target is None:
        raise HTTPException(400, "没有要修改的字段")
    if not sets:
        # 只改了专题：families.bind 已经写完，把 updated_at 也刷一下
        db.ex("UPDATE docs SET updated_at=? WHERE id=?", (db.now(), doc_id))

    sets.append("updated_at=?")
    args.append(db.now())
    args.append(doc_id)
    db.ex(f"UPDATE docs SET {', '.join(sets)} WHERE id=?", args)

    audit.log(audit.UPDATE, user_row=me_row, target_type="doc", target_id=doc_id,
              target_name=str(body.get("title") or row.get("title") or ""),
              ip=_client_ip(request), detail="管理端改: " + ",".join(changed))
    return out(db.row_to_doc(db.doc_by_id(doc_id)))


@app.get("/api/doc/{doc_id}/versions")
def doc_versions(doc_id: str, request: Request):
    """版本列表。

    权限：本人上传的或管理员能看全部版本；其他人只给「有更新」这一事实，
    不给旧版本内容 —— 旧版本可能含已修正的错误内容，不该随便给。
    """
    me_row = _require(request, "view")
    row = db.doc_by_id(doc_id, include_deleted=True)
    if not row:
        raise HTTPException(404, "文档不存在")
    owner = (row.get("owner_id") or "").strip()
    can_see = (not owner) or owner == (me_row.get("id") or "") \
        or users.has_perm(me_row, "manage")
    if not can_see:
        return out({"items": [], "keep": service.VERSION_KEEP, "total": 0})

    items = service.list_versions(doc_id)
    return out({"items": items, "keep": service.VERSION_KEEP, "total": len(items)})


@app.post("/api/doc/{doc_id}/versions/{vid}/restore")
def doc_version_restore(doc_id: str, vid: str, request: Request):
    """回滚到某个历史版本。

    回滚前会把当前内容也归档一份 —— 否则「回滚」本身
    变成不可逆操作，试错了就找不回来。
    """
    me_row = _require(request, "upload")
    row = db.doc_by_id(doc_id, include_deleted=True)
    if not row:
        raise HTTPException(404, "文档不存在")
    _own_doc(row, me_row)

    ver = db.q1("SELECT title FROM doc_versions WHERE id=? AND doc_id=?", (vid, doc_id))
    ok = service.restore_version(doc_id, vid)
    if not ok:
        raise HTTPException(400, "回滚失败（版本不存在或存储不可用）")
    audit.log(audit.UPDATE, user_row=me_row, target_type="doc", target_id=doc_id,
              target_name=row.get("title") or "", ip=_client_ip(request),
              detail=f"回滚到版本 {vid[:8]}（{ver.get('title') if ver else ''}）")
    return out({"restored": True})


@app.post("/api/doc/{doc_id}/replace")
async def doc_replace(doc_id: str, request: Request,
                      files: list[UploadFile] = File(default=[])):
    """替换文档内容（保留 id、归属、合集、进度、分享）。

    为什么不「删了重传」：删了重传会换 id，合集成员、阅读进度、
    已有分享链接全断。而实际场景常是「这份标准更新了，换一版」——
    同一个位置的东西，只是内容变了。
    """
    me_row = _require(request, "upload")
    row = db.doc_by_id(doc_id, include_deleted=True)
    if not row:
        raise HTTPException(404, "文档不存在")
    _own_doc(row, me_row)
    f = (files or [None])[0]
    if not f:
        raise HTTPException(400, "没有选择文件")

    # 先归档当前内容 —— 这一步失败就不该继续替换
    vid = service.archive_current(doc_id, note="替换前自动备份")
    if not vid:
        raise HTTPException(400, "无法备份当前版本，已取消替换")

    name = f.filename or "未命名"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in parser.KIND_BY_EXT:
        raise HTTPException(400, f"不支持的文件类型 .{ext or '(无扩展名)'}")

    import tempfile as _tf
    fd, tmp = _tf.mkstemp(dir=service.FILES_DIR, suffix=".rep")
    size = 0
    h = hashlib.sha256()
    try:
        # 变量不能叫 out —— 会遮蔽模块级的 out() 响应函数，
        # 末尾 return out({...}) 就变成调用文件对象了
        # （报 TypeError: '_io.BufferedWriter' object is not callable）
        with os.fdopen(fd, "wb") as dst:
            while True:
                chunk = f.file.read(1 << 20)
                if not chunk:
                    break
                size += len(chunk)
                if size > service.MAX_UPLOAD_BYTES:
                    raise HTTPException(400, "文件超过大小上限")
                h.update(chunk)
                dst.write(chunk)
        digest = h.hexdigest()

        new_stored = f"{doc_id}.{ext}"
        mime = parser.MIME_BY_EXT.get(ext, "application/octet-stream")
        store.put_file(tmp, service.object_key(new_stored), mime)
        # 本地缓存换新
        cache = os.path.join(service.FILES_DIR, new_stored)
        try:
            os.replace(tmp, cache)
        except OSError:
            pass
        # 旧的预览缓存要清掉（内容变了）
        for p in (os.path.join(service.PREVIEW_DIR, f"{doc_id}.pdf"),):
            try:
                if os.path.exists(p):
                    os.unlink(p)
            except OSError:
                pass

        db.ex(
            "UPDATE docs SET stored=?, ext=?, mime=?, size=?, sha256=?, "
            "status='pending', error='', updated_at=? WHERE id=?",
            (new_stored, ext, mime, size, digest, db.now(), doc_id))
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass

    service.submit_parse(doc_id)
    audit.log(audit.UPDATE, user_row=me_row, target_type="doc", target_id=doc_id,
              target_name=row.get("title") or "", ip=_client_ip(request),
              detail=f"替换内容（{name}，{size} 字节），旧版已归档")
    return out({"replaced": True, "version": vid, "size": size})


@app.get("/api/admin/doc/{doc_id}/history")
def admin_doc_history(doc_id: str, request: Request):
    """某份文档的全部操作记录：谁传的、谁看过、谁下载过、谁改过。"""
    _require(request, "manage")
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")
    return out({
        "doc": {"id": doc_id, "title": row.get("title"), "status": row.get("status"),
                "owner_id": row.get("owner_id") or "", "ocr": row.get("ocr") or 0},
        "items": audit.for_doc(doc_id, limit=200),
    })


# ---------------- 系统管理：审计 ----------------

@app.get("/api/admin/audit")
def admin_audit(request: Request, action: str = "", user_id: str = "",
                target_id: str = "", q: str = "", days: int = 0,
                user: str = "", exclude_user: str = "",
                limit: int = 100, offset: int = 0):
    """审计日志：谁在什么时候做了什么（所有管理员都看全站，不按自己过滤）。

    user / exclude_user 是按用户名精确筛（见 audit.query 的说明）。
    """
    _require(request, "manage")
    r = audit.query(action=action, user_id=user_id, target_id=target_id,
                    q=q, days=days, limit=min(limit, 500), offset=offset,
                    user=user, exclude_user=exclude_user)
    return out(r)


@app.get("/api/admin/searches")
def admin_searches(request: Request, q: str = "", user_id: str = "", days: int = 0,
                   result: str = "", limit: int = 50, offset: int = 0):
    """用户检索记录：谁、什么时候、搜了什么、搜出多少。"""
    _require(request, "manage")
    return out(searchlog.query(q=q, user_id=user_id, days=days, result=result,
                               limit=min(limit, 200), offset=offset))


@app.get("/api/admin/audit/stats")
def admin_audit_stats(request: Request, days: int = 7,
                      user: str = "", exclude_user: str = ""):
    _require(request, "manage")
    return out(audit.stats(days=days, user=user, exclude_user=exclude_user))


@app.post("/api/admin/audit/purge")
async def admin_audit_purge(request: Request):
    """清理旧审计。默认保留 180 天。"""
    me_row = _require(request, "manage")
    body = await request.json()
    days = int(body.get("days") or 180)
    if days < 7:
        raise HTTPException(400, "至少保留 7 天")
    n = audit.purge(days)
    audit.log(audit.UPDATE, user_row=me_row, target_type="audit",
              target_name="审计清理", ip=_client_ip(request),
              detail=f"清理 {days} 天前的 {n} 条")
    return out({"purged": n, "days": days})


# ---------------- 系统管理：统计 ----------------

# ---------------- 系统管理：定时任务 ----------------
#
# 两件事（回收站过期清理 / 审计过期清理）原本靠 cron + .env 里的保留天数，
# 管理员想调天数得出机器改文件重启。改成：
#   · 进程内调度（app/tasks.py），参数存 app_settings
#   · 这个分页把所有任务、上次执行结果、可调参数摆出来
#   · 能改周期（小时，0=关）与保留天数，还能「立即执行」一次
#
# 权限一律 manage（和其余管理接口一致）。

@app.get("/api/admin/tasks")
def admin_tasks(request: Request):
    _require(request, "manage")
    return out(tasks.state())


@app.post("/api/admin/tasks/{job_id}")
async def admin_task_update(job_id: str, request: Request):
    """改周期 / 保留天数。body: {hours?, keep_days?}"""
    me_row = _require(request, "manage")
    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body or {}
    try:
        st = tasks.update(job_id,
                          hours=body.get("hours") if "hours" in body else None,
                          keep_days=body.get("keep_days") if "keep_days" in body else None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit.log(audit.UPDATE, user_row=me_row, target_type="task", target_id=job_id,
              target_name="定时任务", ip=_client_ip(request),
              detail="改设置 " + json.dumps({k: body[k] for k in body if k in
                                             ("hours", "keep_days")}, ensure_ascii=False))
    return out(st)


@app.post("/api/admin/tasks/{job_id}/run")
async def admin_task_run(job_id: str, request: Request):
    """立即跑一次（不等到期）。清理不可逆，前端应二次确认。"""
    me_row = _require(request, "manage")
    try:
        res = tasks.run_now(job_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if res.get("skipped"):
        return out({"ok": False, "skipped": True, "n": 0,
                    "detail": res.get("detail") or ""})
    audit.log(audit.UPDATE, user_row=me_row, target_type="task", target_id=job_id,
              target_name="定时任务", ip=_client_ip(request),
              detail=f"手动执行，处理 {res.get('n')} 项"
                     + (f"（{res['detail'][:120]}）" if res.get("detail") else ""))
    return out(res)


@app.get("/api/admin/tags")
def admin_tags(request: Request):
    """标签清单（带份数）。

    标签是自动从标题猜出来的（_guess_tags），攒久了会有一堆
    近义词和错字，需要人工整理 —— 但没有管理入口就只能一个个
    文档去改，很不现实。
    """
    _require(request, "manage")
    counts: dict[str, int] = {}
    rows = db.q(f"SELECT tags FROM docs WHERE tags<>'[]' AND {db.ALIVE}")
    for r in rows:
        try:
            for t in json.loads(r["tags"] or "[]"):
                t = str(t).strip()
                if t:
                    counts[t] = counts.get(t, 0) + 1
        except Exception:
            pass
    items = sorted(({"name": k, "count": v} for k, v in counts.items()),
                   key=lambda x: (-x["count"], x["name"]))
    return out({"items": items, "total_tags": len(items),
                "tagged_docs": len(rows)})


@app.post("/api/admin/tags/rename")
def admin_tag_rename(request: Request, payload: dict = Body(...)):
    """重命名标签（全库生效）。合并近义词也用它：改成已存在的名字即可。"""
    me_row = _require(request, "manage")
    old = str(payload.get("from") or "").strip()
    new = str(payload.get("to") or "").strip()[:24]
    if not old or not new:
        raise HTTPException(400, "参数缺失")
    if old == new:
        return out({"updated": 0})

    n = 0
    rows = db.q(f"SELECT id, tags FROM docs WHERE tags LIKE ? AND {db.ALIVE}",
                (f'%"{old}"%',))
    for r in rows:
        try:
            tags = json.loads(r["tags"] or "[]")
        except Exception:
            continue
        if old not in tags:
            continue
        # 去重：改名后可能与已有标签重复（合并场景）
        merged = list(dict.fromkeys([(new if t == old else t) for t in tags]))
        db.ex("UPDATE docs SET tags=?, updated_at=? WHERE id=?",
              (json.dumps(merged, ensure_ascii=False), db.now(), r["id"]))
        n += 1

    audit.log(audit.UPDATE, user_row=me_row, target_type="tag", target_id=old,
              target_name=new, ip=_client_ip(request),
              detail=f"重命名标签 {old} → {new}，影响 {n} 份文档")
    return out({"updated": n})


@app.delete("/api/admin/tags")
def admin_tag_delete(request: Request, name: str = Query("")):
    """删除标签（从所有文档上摘掉，不影响文档本身）。"""
    me_row = _require(request, "manage")
    name = (name or "").strip()
    if not name:
        raise HTTPException(400, "参数缺失")

    n = 0
    rows = db.q(f"SELECT id, tags FROM docs WHERE tags LIKE ? AND {db.ALIVE}",
                (f'%"{name}"%',))
    for r in rows:
        try:
            tags = json.loads(r["tags"] or "[]")
        except Exception:
            continue
        if name not in tags:
            continue
        left = [t for t in tags if t != name]
        db.ex("UPDATE docs SET tags=?, updated_at=? WHERE id=?",
              (json.dumps(left, ensure_ascii=False), db.now(), r["id"]))
        n += 1

    audit.log(audit.UPDATE, user_row=me_row, target_type="tag", target_id=name,
              target_name=name, ip=_client_ip(request),
              detail=f"删除标签，从 {n} 份文档上摘除")
    return out({"updated": n})


@app.get("/api/admin/popular")
def admin_popular(request: Request, days: int = 30, limit: int = 20):
    """阅读统计：最常被看/下载的文档。

    数据来自 audit_logs（view + download），不用另建计数表 ——
    审计已经记了每次访问，聚合一下就有，还能按时间段看。
    代价是查得慢一点，但有 idx_audit_action / idx_audit_time，
    几十万条也就是几十毫秒。
    """
    _require(request, "manage")
    days = max(1, min(int(days or 30), 365))
    limit = max(1, min(int(limit or 20), 100))

    # 排序必须包一层子查询：PostgreSQL 不允许在 ORDER BY 的表达式里
    # 引用 SELECT 别名（`ORDER BY views + downloads*2` 会报
    # column "views" does not exist），别名只能单独引用。
    rows = db.q(
        "SELECT * FROM ("
        "  SELECT a.target_id AS doc_id, "
        "         COUNT(*) FILTER (WHERE a.action='view') AS views, "
        "         COUNT(*) FILTER (WHERE a.action='download') AS downloads, "
        "         MAX(a.created_at) AS last_at "
        "  FROM audit_logs a "
        "  WHERE a.action IN ('view','download') AND a.target_id <> '' "
        "    AND a.created_at > now() - (%s || ' days')::interval "
        "  GROUP BY a.target_id"
        ") t ORDER BY (t.views + t.downloads * 2) DESC LIMIT %s",
        (str(days), limit))

    # 补上标题：审计里没存（怕改名后不一致），实时查
    out_items = []
    for r in rows:
        d = db.q1(f"SELECT id, title, kind, family FROM docs WHERE id=? AND {db.ALIVE}",
                  (r["doc_id"],))
        if not d:
            continue          # 已删除的文档不统计
        out_items.append({
            "id": d["id"], "title": d["title"], "kind": d["kind"],
            "family": d.get("family") or "",
            "views": int(r["views"] or 0),
            "downloads": int(r["downloads"] or 0),
            "last_at": str(r["last_at"] or ""),
        })

    # 总览：这段时间的阅读/下载总量与活跃用户数
    tot = db.q1(
        "SELECT COUNT(*) FILTER (WHERE action='view') v, "
        "       COUNT(*) FILTER (WHERE action='download') d, "
        "       COUNT(DISTINCT user_id) u "
        "FROM audit_logs WHERE action IN ('view','download') "
        "  AND created_at > now() - (%s || ' days')::interval", (str(days),))

    return out({"items": out_items, "days": days,
                "total_views": int((tot or {}).get("v") or 0),
                "total_downloads": int((tot or {}).get("d") or 0),
                "active_users": int((tot or {}).get("u") or 0)})


@app.get("/api/admin/stats")
def admin_stats(request: Request):
    """总览统计：文档数、专题数、占用空间、解析状态分布、存储明细。"""
    _require(request, "manage")

    base = db.stats()
    # 统计一律排除回收站：那里是「待删」的东西，不该混进容量与份数
    A = db.ALIVE
    by_kind = db.q(f"SELECT kind, COUNT(*) c, COALESCE(SUM(size),0) b FROM docs "
                   f"WHERE {A} GROUP BY kind ORDER BY c DESC")
    by_status = db.q(f"SELECT COALESCE(NULLIF(status,''),'unknown') s, COUNT(*) c FROM docs "
                     f"WHERE {A} GROUP BY 1 ORDER BY c DESC")
    fams = db.q(f"SELECT family, COUNT(*) c, COALESCE(SUM(size),0) b FROM docs "
                f"WHERE family<>'' AND {A} GROUP BY family ORDER BY c DESC LIMIT 20")
    top_docs = db.q(f"SELECT id, title, size, kind, page_count FROM docs "
                    f"WHERE {A} ORDER BY size DESC LIMIT 10")
    by_month = db.q(f"SELECT substring(created_at,1,7) m, COUNT(*) c FROM docs "
                    f"WHERE created_at<>'' AND {A} GROUP BY 1 ORDER BY 1 DESC LIMIT 12")
    ocr_cnt = db.q1(f"SELECT COUNT(*) c FROM docs WHERE COALESCE(ocr,0)=1 AND {A}") or {"c": 0}
    failed = db.q(f"SELECT id, title, error FROM docs WHERE status='failed' AND {A} "
                  "ORDER BY updated_at DESC LIMIT 10")
    trash_cnt = db.q1("SELECT COUNT(*) c FROM docs WHERE COALESCE(deleted_at,'')<>''") or {"c": 0}
    users_cnt = db.q1("SELECT COUNT(*) c FROM users") or {"c": 0}
    users_active = db.q1("SELECT COUNT(*) c FROM users WHERE enabled=1") or {"c": 0}
    shares_cnt = db.q1("SELECT COUNT(*) c FROM shares") or {"c": 0}
    shares_live = db.q1("SELECT COUNT(*) c FROM shares WHERE expires_at IS NULL "
                        "OR expires_at > now()") or {"c": 0}
    visits_cnt = db.q1("SELECT COUNT(*) c FROM share_visits") or {"c": 0}
    audit_cnt = db.q1("SELECT COUNT(*) c FROM audit_logs") or {"c": 0}
    calls_cnt = db.q1("SELECT COUNT(*) c FROM agent_calls") or {"c": 0}
    tokens_cnt = db.q1("SELECT COUNT(*) c FROM agent_tokens WHERE enabled=1") or {"c": 0}

    def mb(n):
        return round(float(n or 0) / 1024 / 1024, 2)

    return out({
        "docs": base["docs"],
        "bytes": base["bytes"],
        "mb": mb(base["bytes"]),
        "gb": round(float(base["bytes"] or 0) / 1024 / 1024 / 1024, 3),
        "families": base["families"],
        "pages": base["pages"],
        "chars": base["chars"],
        "ocr_docs": int(ocr_cnt["c"]),
        "by_kind": [{"key": r["kind"], "count": r["c"], "mb": mb(r["b"])} for r in by_kind],
        "by_status": [{"key": r["s"], "count": r["c"]} for r in by_status],
        "top_families": [{"key": r["family"], "count": r["c"], "mb": mb(r["b"])} for r in fams],
        "top_docs": [dict(r) for r in top_docs],
        "by_month": [{"key": r["m"], "count": r["c"]} for r in by_month],
        "failed_docs": [{"id": r["id"], "title": r["title"],
                         "error": (r["error"] or "")[:160]} for r in failed],
        "users": {"total": int(users_cnt["c"]), "active": int(users_active["c"])},
        "shares": {"total": int(shares_cnt["c"]), "live": int(shares_live["c"]),
                   "visits": int(visits_cnt["c"])},
        "audit": {"total": int(audit_cnt["c"])},
        "agent": {"calls": int(calls_cnt["c"]), "tokens": int(tokens_cnt["c"])},
    })


# ---------------- 用户与角色管理（需 manage 权限） ----------------

@app.get("/api/users/meta")
def users_meta(request: Request):
    _require(request, "manage")
    return out(users.meta())


@app.get("/api/users")
def users_list(request: Request, q: str = "", role: str = "", status: str = "",
               limit: int = 500, offset: int = 0):
    """用户列表（管理页用）。

    不带参数时行为与旧版一致（全部用户、按角色+创建时间排序），
    所以管理页之外的调用方（测试、脚本）不用改。
    q 搜账号/昵称，role 按角色，status = enabled / disabled，limit/offset 分页。
    """
    _require(request, "manage")
    me_row = _current_user(request) or {}
    r = users.search(q=q, role=role, status=status,
                     limit=max(1, min(limit, 1000)), offset=max(0, offset))
    return out({"items": r["items"], "total": r["total"], "self_id": me_row.get("id")})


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
        # 「不存在」是 404，其余（删自己、最后一个管理员）是 400。
        # 全判 400 会让调用方分不清「参数错」和「资源没了」。
        raise HTTPException(404 if "不存在" in str(e) else 400, str(e))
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


@app.api_route("/manifest.webmanifest", methods=["GET", "HEAD"])
def manifest(request: Request):
    """PWA manifest。

    必须从站点根提供（不能只放 /static/ 下）：manifest 里的 scope
    决定了 Service Worker 能控制哪些页面，放在 /static/ 就只能控制
    静态资源，页面导航拦不到，离线打开会白屏。
    路径里的 __PREFIX__ 按反代前缀替换，子路径部署也能用。
    """
    raw = open(os.path.join(STATIC_DIR, "manifest.webmanifest"),
               encoding="utf-8").read()
    body = raw.replace("__PREFIX__", req_prefix(request))
    return Response(content=body, media_type="application/manifest+json",
                    headers={"Cache-Control": "no-cache"})


@app.api_route("/sw.js", methods=["GET", "HEAD"])
def service_worker(request: Request):
    """Service Worker 也必须从站点根提供 —— scope 不能超出脚本所在目录。"""
    raw = open(os.path.join(STATIC_DIR, "sw.js"), encoding="utf-8").read()
    body = raw.replace("__PREFIX__", req_prefix(request))
    return Response(
        content=body, media_type="application/javascript",
        headers={
            # SW 自身绝不能被缓存，否则改了版本号用户也拿不到新的
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Service-Worker-Allowed": req_prefix(request) + "/",
        })


@app.api_route("/offline", methods=["GET", "HEAD"], response_class=HTMLResponse)
def offline_page(request: Request):
    """离线兜底页（Service Worker 在导航失败时回落到这里）。

    样式全部内联：断网时 app.css 可能也没缓存成功，
    这时还去引用外部样式表只会让页面变成裸 HTML。
    """
    raw = open(os.path.join(STATIC_DIR, "offline.html"), encoding="utf-8").read()
    body = _localize(raw, request).replace("__PREFIX__", req_prefix(request))
    resp = HTMLResponse(body)
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def index(request: Request):
    return _page("index.html", request)


@app.api_route("/me", methods=["GET", "HEAD"], response_class=HTMLResponse)
@app.api_route("/me/{sub}", methods=["GET", "HEAD"], response_class=HTMLResponse)
def me_page(request: Request, sub: str = ""):
    """「我的」是个中心页，子页共用同一份 HTML，由前端按路径分发。

    为什么不做成单页里的一个 tab：刷新就得回到主页、分享/后退都丢上下文。
    用真实路径（/me、/me/docs、/me/account …）后，刷新任意一页都停在原地，
    浏览器后退也自然。
    """
    return _page("index.html", request)


@app.api_route("/topics", methods=["GET", "HEAD"], response_class=HTMLResponse)
def topics_page(request: Request):
    """专题总览页。

    原来专题总览只存在于 SPA 内的一个视图（点侧栏「全部」才到），
    地址栏还是 `/` —— 刷新掉回书架、也没法把「全部专题」发给别人。
    现在给它一个真实路径，和 /me 一样由前端按 location.pathname 分发。
    """
    return _page("index.html", request)


@app.api_route("/hot", methods=["GET", "HEAD"], response_class=HTMLResponse)
def hot_page(request: Request):
    """热榜页（热门专题 + 热门文档）。同样是真实路径，可刷新可分享。"""
    return _page("index.html", request)


@app.api_route("/r/{doc_id}", methods=["GET", "HEAD"], response_class=HTMLResponse)
def reader(doc_id: str, request: Request):
    return _page("reader.html", request)


@app.api_route("/admin", methods=["GET", "HEAD"], response_class=HTMLResponse)
@app.api_route("/admin/{tab}", methods=["GET", "HEAD"], response_class=HTMLResponse)
def admin_page(request: Request, tab: str = ""):
    """系统管理（统计 / 文档 / 专题 / 审计 / 检索 / 分享 / 用户 / 令牌 / 标签 / 回收站 / 定时）。

    地址分两种形态，同一份页面：
      · 桌面：/admin#docs 这类 hash（页签之间切不刷新）
      · 手机：/admin/docs 这类真实路径（手机上一次只看一个分区，
        有「返回」能回 /admin 目录页，也能被浏览器历史记住）
    tab 只做合法性兜底 —— 具体渲染在 admin.js，未知值会被它回落到目录/统计。

    权限由页面前端和每个接口双重校验：前端只是不显示，
    真正的拦截在 `_require(request, "manage")`。
    """
    return _page("admin.html", request)


@app.get("/healthz")
def healthz():
    return {"ok": True, "docs": db.stats()["docs"],
            "db": db.health(), "storage": store.health()}


# ---------------- 文档列表 / 详情 ----------------

@app.get("/api/docs")
def list_docs(request: Request, kind: str = "", family: str = "", batch: str = "",
              year: str = "", month: str = "", unfiled: int = 0, sort: str = "new",
              limit: int = 60, offset: int = 0):
    where, args = [], []
    # 普通用户不该看到「仅管理员」专题里的文档（与 /api/families 的过滤一致）
    me_row = _current_user(request) or {}
    if not users.has_perm(me_row, "manage"):
        where.append("NOT EXISTS (SELECT 1 FROM families f WHERE f.id = docs.family_id "
                     "AND COALESCE(f.visibility,'internal')='admin_only')")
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
    # 回收站里的文档不该出现在书架
    where.append(f"COALESCE(deleted_at,'')=''")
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


@app.get("/api/doc-status")
def doc_status(request: Request, ids: str = ""):
    """批量查解析状态（供上传后轮询）。

    为什么单独开一个：上传完只是「文件进了库」，还要解析才能读。
    解析队列只有 2 个线程，一次传 20 份要排很久，用户传完就走，
    回头点开发现还在解析 —— 不知道要等多久也不知道有没有失败。

    前端传完立刻开始轮询这个接口，把「解析中 3/20」显示出来，
    全部 ready/failed 就停。只回必要字段，几十个 id 也就几 KB，
    比反复请求 /api/docs（带全部元数据 + 分组）轻得多。
    """
    if not ids:
        return out({"items": []})
    idlist = [i.strip() for i in ids.split(",") if i.strip()][:200]
    if not idlist:
        return out({"items": []})
    me_row = _current_user(request) or {}
    ph = ",".join(["?"] * len(idlist))
    rows = db.q(
        f"SELECT id, status, error, page_count, title, owner_id FROM docs "
        f"WHERE id IN ({ph}) AND {db.ALIVE}", idlist)

    can_manage = users.has_perm(me_row, "manage")
    uid = me_row.get("id") or ""
    items = []
    for r in rows:
        # 归属不是自己的文档不该暴露状态（标题也不给）
        if not can_manage and (r.get("owner_id") or "") not in ("", uid):
            continue
        items.append({
            "id": r["id"],
            "title": r["title"],
            "status": r["status"] or "",
            "error": (r.get("error") or "")[:200],
            "pages": r.get("page_count") or 0,
            # 进度条用：pending/parsing 都算「没准备好」
            "done": (r["status"] or "") in ("ready", "failed"),
        })
    return out({"items": items})


@app.get("/api/facets")
def facets():
    return out(searcher.facets())


@app.get("/api/stats")
def stats():
    return out(db.stats())


@app.get("/api/hot")
def hot_board(request: Request, days: str = "7", limit: str = "12"):
    """热榜：最近 days 天里大家看得最多的文档与专题。

    数据来自 audit_logs（读/下载都会记），所以「热」是真实发生的，
    不是按上传时间倒序假装出来的。时间窗只接受 1/7/30，
    别的值回落到 7 天 —— 防止有人传个超大值让整张审计表参与聚合。

    参数按字符串收、再在 hot 里自己解析：写成 int 的话 `?days=abc`
    会被 FastAPI 直接打回 422，用户只是改错地址栏就白屏一次；
    回落到默认值更友好，也照旧挡住了超大值。

    admin_only 专题里的文档对普通用户既不出现在文档榜、也不把热度
    算进专题榜：只藏标题不藏计数，等于用榜单泄露「有个你无权看的专题很热」。
    """
    me_row = _current_user(request) or {}
    return out(hot.payload(days=days, limit=limit,
                           admin=users.has_perm(me_row, "manage")))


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
    sibs = db.q(f"SELECT id, title, kind, created_at FROM docs WHERE family=? AND id<>? "
                f"AND {db.ALIVE} ORDER BY created_at, title",
                (d.get("family", ""), doc_id)) if d.get("family") else []
    d["siblings"] = [dict(s) for s in sibs]
    # 分享模式（?share=token）：同专题列表以「这个分享能看到的范围」为准。
    # 按 family 名字取会漏/多 —— 名字是快照，family_id 才是权威绑定。
    _stok = (request.query_params.get("share") or "").strip()
    if _stok and _share_allows(request, doc_id):
        _srow = share.get_by_token(_stok)
        if _srow and (_srow.get("scope") or "doc") == "family":
            _ids = {m["id"] for m in share.members_of(dict(_srow))}
            d["siblings"] = [dict(s) for s in sibs if s["id"] in _ids]
            d["share_scope"] = "family"
        else:
            # 单文档分享：同专题其它文档本来就不在授权范围里，
            # 侧栏/文末如果还列出它们，点进去只会 404/跳登录 —— 直接不给。
            d["siblings"] = []
            d["share_scope"] = "doc"
    # HTML 原件交给 iframe 渲染，给它签一个短期凭证
    if (row.get("ext") or "").lower() in ("html", "htm"):
        d["htmlToken"] = _html_token(doc_id)
    # 查看也算一种「谁看过」的记录，但量很大：只在有人真正打开阅读页时记
    me_row = _current_user(request)
    if me_row:
        audit.log(audit.VIEW, user_row=me_row, target_type="doc", target_id=doc_id,
                  target_name=row.get("title") or "", ip=_client_ip(request),
                  ua=(request.headers.get("user-agent") or "")[:200])
    return out(d)


@app.delete("/api/doc/{doc_id}")
def doc_delete(doc_id: str, request: Request):
    """删除（移入回收站）。

    自己的文档直接放行；删别人的需要 delete 权限。
    只要求登录 + 归属，不要求全局 delete —— 否则普通用户
    连自己传错的文件都删不掉，回收站失去意义。
    """
    me_row = _require(request, "view")
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")
    _own_doc(row, me_row, perm="delete")
    ok = service.delete_doc(doc_id)
    if ok and row:
        audit.log(audit.DELETE, user_row=me_row, target_type="doc", target_id=doc_id,
                  target_name=row.get("title") or "", ip=_client_ip(request),
                  detail=f"移入回收站（{service.trash_keep_days()} 天内可恢复）"
                         f" 大小 {row.get('size') or 0} 字节")
    return out({"deleted": ok, "trash": True,
                "keep_days": service.trash_keep_days()})


# ---------------- 回收站 ----------------

@app.get("/api/trash")
def trash(request: Request, limit: int = 100, offset: int = 0):
    """回收站列表。

    普通用户只能看自己删的，管理员看全部 —— 与文档归属规则一致。
    """
    me_row = _current_user(request) or {}
    if not users.has_perm(me_row, "view"):
        raise HTTPException(403, "需要「查看」权限")
    # 不再要求 delete 权限：回收站是「自己删的东西」，
    # 能不能删由归属决定（见 doc_delete），不是由权限位决定。
    owner = "" if users.has_perm(me_row, "manage") else (me_row.get("id") or "")
    return out(service.trash_list(limit=min(limit, 500), offset=offset, owner_id=owner))


@app.post("/api/trash/{doc_id}/restore")
def trash_restore(doc_id: str, request: Request):
    """从回收站恢复。"""
    me_row = _require(request, "view")
    row = db.doc_by_id(doc_id, include_deleted=True)
    if not row:
        raise HTTPException(404, "文档不存在")
    _own_doc(row, me_row, perm="delete")
    ok = service.restore_doc(doc_id)
    if ok:
        audit.log(audit.UPDATE, user_row=me_row, target_type="doc", target_id=doc_id,
                  target_name=row.get("title") or "", ip=_client_ip(request),
                  detail="从回收站恢复")
    return out({"restored": ok})


@app.delete("/api/trash/{doc_id}")
def trash_purge(doc_id: str, request: Request):
    """彻底删除（不可恢复）。

    只允许删回收站里的 —— 直接调这个接口删活文档必须失败，
    否则一次误调就把正常文档抹了。
    """
    me_row = _require(request, "view")
    row = db.doc_by_id(doc_id, include_deleted=True)
    if not row:
        raise HTTPException(404, "文档不存在")
    _own_doc(row, me_row, perm="delete")
    if not (row.get("deleted_at") or ""):
        raise HTTPException(400, "文档不在回收站，请先删除")
    ok = service.purge_doc(doc_id)
    if ok:
        audit.log(audit.DELETE, user_row=me_row, target_type="doc", target_id=doc_id,
                  target_name=row.get("title") or "", ip=_client_ip(request),
                  detail="彻底删除（不可恢复）")
    return out({"purged": ok})


@app.post("/api/doc/{doc_id}/update")
def doc_update(doc_id: str, request: Request, payload: dict = Body(...)):
    me_row = _require(request, "upload")
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")
    _own_doc(row, me_row)

    # 专题走实体绑定，不当普通文本字段处理。
    #
    # 以前「专题」只是一个可自由输入的字符串，保存就直接 UPDATE docs.family。
    # 现在专题是实体（families 表 + docs.family_id），如果还允许直接写字符串，
    # 就会出现「文档的 family 叫 X，但没有任何专题叫 X」的孤儿状态 ——
    # 这些文档在专题页里看不到，在侧栏专题列表里也看不到，直接蒸发。
    # 所以：名字必须先存在于 families 里，否则拒绕，提示先去建专题。
    fam_notice = ""
    fam_arg = None
    if "family_id" in payload:
        fam_arg = str(payload.get("family_id") or "").strip()
    elif "family" in payload:
        want = str(payload.get("family") or "").strip()
        if not want:
            fam_arg = ""
        else:
            hit = families.by_name(want)
            if not hit:
                raise HTTPException(
                    400, f"专题「{want}」不存在。请先到专题页创建，或从下拉里选一个已有专题。")
            fam_arg = hit["id"]
    if fam_arg is not None:
        try:
            families.bind(doc_id, fam_arg)
        except families.FamilyError as e:
            raise HTTPException(400, str(e))

    fields = ["title", "kind", "batch", "doc_no", "year", "publisher", "note"]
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
        # 记下改了哪些字段（值不记，有些字段可能很长）
        changed = [k for k in payload.keys() if k in fields or k == "tags"]
        if fam_arg is not None:
            changed.append("family")
        audit.log(audit.UPDATE, user_row=me_row, target_type="doc", target_id=doc_id,
                  target_name=str(payload.get("title") or row.get("title") or ""),
                  ip=_client_ip(request), detail="字段: " + ",".join(changed))
    return out(db.row_to_doc(db.doc_by_id(doc_id)))


@app.post("/api/doc/{doc_id}/reparse")
def doc_reparse(doc_id: str, request: Request):
    me_row = _require(request, "upload")
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")
    db.set_status(doc_id, "pending")
    service.submit_parse(doc_id)
    audit.log(audit.REPARSE, user_row=me_row, target_type="doc", target_id=doc_id,
              target_name=row.get("title") or "", ip=_client_ip(request))
    return out({"queued": True})


# ---------------- 上传 ----------------

@app.post("/api/upload")
async def upload(request: Request,
                 files: list[UploadFile] = File(default=[]),
                 family: str = Form(""), family_id: str = Form(""),
                 batch: str = Form(""), tags: str = Form(""), kind: str = Form("")):
    me_row = _require(request, "upload")
    results = []
    for f in files or []:
        try:
            name = f.filename or "未命名"
            res = service.save_upload(name, f.file,
                                      {"family": family, "family_id": family_id,
                                       "batch": batch, "tags": tags,
                                       "kind": kind, "owner_id": me_row["id"]})
            results.append(res)
            # 审计：谁传了什么（这是「谁上传过什么文档」的唯一来源）
            audit.log(audit.UPLOAD, user_row=me_row, target_type="doc",
                      target_id=res.get("id", ""), target_name=name[:200],
                      ip=_client_ip(request),
                      ua=(request.headers.get("user-agent") or "")[:200],
                      detail=(f"重复文件，已存在 {res.get('id')}" if res.get("duplicate")
                              else f"专题={family or '自动'} 大小={res.get('size', 0)}"))
        except Exception as e:
            results.append({"error": f"{name}: {e}"})
            audit.log(audit.UPLOAD, user_row=me_row, target_type="doc",
                      target_name=name[:200], ip=_client_ip(request),
                      detail=f"失败: {type(e).__name__}: {e}"[:300])
    return out({"files": results})


# ---------------- 检索 ----------------

@app.get("/api/search")
def search(request: Request, q: str = "", kind: str = "", family: str = "",
           batch: str = "", tag: str = "", year: str = "", month: str = "",
           unfiled: int = 0, group: str = "family", sort: str = "new",
           mode: str = "exact", limit: int = 60, offset: int = 0):
    # admin 开关只用于「看见 admin_only 专题里的文档」。
    # 普通用户看不到这些文档 —— 只藏专题名不藏文档等于开关没作用。
    me_row = _current_user(request) or {}
    t0 = time.time()
    r = searcher.search(q=q, kind=kind, family=family, batch=batch, tag=tag,
                        year=year, month=month, unfiled=unfiled, group=group,
                        sort=sort, mode=mode, limit=limit, offset=offset,
                        admin=users.has_perm(me_row, "manage"))
    # 记一条「人搜了什么」（系统管理 → 检索）。只记有 q 的；
    # 打字延续 / 连续点筛选由 searchlog 自己合并，不在这里判。
    # 只记第一页：翻页 / 滚动加载不是新的检索，否则一条搜索会变成十几条。
    if q and offset == 0 and me_row:
        top = [{"id": d.get("id", ""), "title": d.get("title", "")}
               for d in (r.get("docs") or [])[:5]]
        searchlog.log(user_row=me_row, q=q,
                      filters={"kind": kind, "family": family, "batch": batch,
                               "tag": tag, "year": year, "month": month,
                               "unfiled": unfiled,
                               # 默认的 exact 不用记 —— 每行都写「检索方式: 精确」
                               # 是噪音，筛选列只在真有筛选时才有内容
                               "mode": "" if mode == "exact" else mode},
                      total=int(r.get("total") or 0),
                      hits=int(r.get("total_hits") or 0),
                      top=top, ms=int((time.time() - t0) * 1000),
                      ip=_client_ip(request))
    return out(r)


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
def doc_download(doc_id: str, request: Request):
    """下载：同样走预签名直链。"""
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")
    try:
        url = store.presign_get(service.object_key(row["stored"]), expires=3600,
                               filename=_download_name(row), inline=False)
    except store.StorageError as e:
        raise HTTPException(e.status, str(e))
    # 审计：谁下载了什么。放在成功拿到直链之后，
    # 拿不到直链的失败不记成「下载过」。
    me_row = _current_user(request)
    if me_row:
        audit.log(audit.DOWNLOAD, user_row=me_row, target_type="doc",
                  target_id=doc_id, target_name=row.get("title") or "",
                  ip=_client_ip(request),
                  ua=(request.headers.get("user-agent") or "")[:200],
                  detail=f"大小 {row.get('size') or 0} 字节")
    return RedirectResponse(url, status_code=302)


def _build_zip(rows: list[dict]) -> tuple[str, list[str], int]:
    """把若干文档的原件写进一个临时 zip。

    返回 (zip 路径, 实际入包的文件名列表, 总字节)。
    内存策略：不整个读进内存 —— 先写临时文件，调用方流式发完再删。
    这样 200MB 的包也只占磁盘不占内存。
    """
    used: dict[str, int] = {}
    names: list[str] = []
    fd, tmpzip = tempfile.mkstemp(suffix=".zip", prefix="all-docs-")
    os.close(fd)
    total_bytes = 0
    try:
        with zipfile.ZipFile(tmpzip, "w", zipfile.ZIP_DEFLATED,
                             compresslevel=1) as zf:
            for row in rows:
                stored = row.get("stored") or ""
                if not stored:
                    continue
                try:
                    path = service.local_path(row)
                except Exception:
                    continue          # 单份取不到不该让整包失败
                if not path or not os.path.exists(path):
                    continue
                name = _download_name(row)
                # 同名加 (2)(3)
                if name in used:
                    used[name] += 1
                    base, dot, ext = name.rpartition(".")
                    name = (f"{base}({used[name]}).{ext}" if dot
                            else f"{name}({used[name]})")
                else:
                    used[name] = 1
                try:
                    zf.write(path, arcname=name)
                    names.append(name)
                    total_bytes += os.path.getsize(path)
                except OSError:
                    continue

        if not used:
            raise HTTPException(404, "所选文档的原件都不可用")
    except BaseException:
        try:
            os.unlink(tmpzip)
        except OSError:
            pass
        raise
    return tmpzip, names, total_bytes


def _zip_response(tmpzip: str, fname: str):
    """把临时 zip 流式发出去，发完（或客户端断开）删掉临时文件。"""
    def stream_file():
        try:
            with open(tmpzip, "rb") as f:
                while True:
                    chunk = f.read(1 << 20)
                    if not chunk:
                        break
                    yield chunk
        finally:
            try:
                os.unlink(tmpzip)
            except OSError:
                pass

    size = os.path.getsize(tmpzip)
    # 文件名含中文，必须走 RFC 5987 编码，否则 header 直接报 latin-1 错误
    quoted = urllib.parse.quote(fname)
    return StreamingResponse(
        stream_file(), media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
            "Content-Length": str(size),
            "Cache-Control": "no-store",
        })


@app.post("/api/download-zip")
async def download_zip(request: Request):
    """批量打包下载。

    为什么要服务端打包：一次选 20 份逐个点下载，浏览器会弹 20 次
    「是否允许多文件下载」，很多浏览器默认拦截；而且用户还得自己
    建文件夹归档。打包成一个 zip 一次搞定。
    """
    _require(request, "download")

    # 两种入参都支持：
    #   · 表单（前端用隐藏 form 提交，让浏览器自己接管下载流，
    #     大包不会整个读进 JS 内存）
    #   · JSON（脚本/agent 调用方便）
    ids: list[str] = []
    ctype = (request.headers.get("content-type") or "").lower()
    if "application/json" in ctype:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        raw = (payload or {}).get("ids") or []
        ids = raw if isinstance(raw, list) else str(raw).split(",")
    else:
        try:
            form = await request.form()
        except Exception:
            form = {}
        ids = str((form or {}).get("ids") or "").split(",")

    # 上面已经截断到 200 条 —— 一次打包太多会长时间占着临时磁盘，
    # 也没人真的会一次下载几百份。截断比报错好：多选了就打包前 200 份。
    ids = [i.strip() for i in ids if i and str(i).strip()][:200]
    if not ids:
        raise HTTPException(400, "没有选中文档")

    me_row = _current_user(request) or {}
    ph = ",".join(["?"] * len(ids))
    rows = db.q(f"SELECT * FROM docs WHERE id IN ({ph}) AND {db.ALIVE}", list(ids))
    if not rows:
        raise HTTPException(404, "没有可下载的文档")

    tmpzip, names, total_bytes = _build_zip([dict(r) for r in rows])

    stamp = time.strftime("%Y%m%d-%H%M")
    fname = f"文档打包-{stamp}.zip"
    # 审计：整包算一次下载，detail 里记份数与总大小
    if me_row:
        audit.log(audit.DOWNLOAD, user_row=me_row, target_type="doc",
                  target_id="", target_name=fname,
                  ip=_client_ip(request),
                  ua=(request.headers.get("user-agent") or "")[:200],
                  detail=f"打包 {len(names)} 份，{total_bytes} 字节")
    return _zip_response(tmpzip, fname)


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
    # 必须排除回收站里的文档。
    # 这里的 JOIN 只是取标题/页数等展示字段，但「已删文档」不该出现在
    # 阅读记录里 —— 用户删掉一份东西之后，最不该看到的就是它还在
    # 「我读过的」列表里，点进去还 404。
    # 2026-12-22 佳瑞报：删了一张图片，首页「最近阅读」还挂着它。
    rows = db.q(f"SELECT p.*, d.title, d.kind, d.page_count, d.family, d.thumb "
                f"FROM progress p JOIN docs d ON d.id=p.doc_id "
                f"WHERE p.user_id=? AND {db.ALIVE} "
                f"ORDER BY p.updated_at DESC LIMIT 30", (row.get("id") or "",))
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
def home(request: Request):
    st = db.stats()
    recent = [db.row_to_doc(r) for r in
              db.q(f"SELECT * FROM docs WHERE {db.ALIVE} "
                   "ORDER BY created_at DESC LIMIT 12")]
    # 书架上的专题只出「可见 + 未归档」的。
    # 之前这里直接按 docs.family 分组，导致：
    #   · 设为「仅管理员」的专题照样出现在普通用户的书架上（只是名字）
    #   · 已归档的专题还在书架占位（归档的语义就是「收起来」）
    # 与 /api/families 的过滤口径保持一致。
    _me = _current_user(request) or {}
    _admin = users.has_perm(_me, "manage")
    rows = db.q(
        f"SELECT f.id, f.name AS family, COUNT(d.id) c, MAX(d.created_at) latest, "
        f"COUNT(DISTINCT substring(d.created_at,1,7)) nm "
        f"FROM families f JOIN docs d ON d.family_id = f.id "
        f"WHERE COALESCE(f.status,'active')='active' AND {db.ALIVE} "
        + ("" if _admin else "AND COALESCE(f.visibility,'internal')<>'admin_only' ")
        + "GROUP BY f.id, f.name")
    fams = [{"id": r["id"], "key": r["family"], "count": r["c"], "latest": r["latest"] or "",
             "nm": r["nm"] or 0} for r in rows]
    # 排序分两档，避免「份数多但一段时间没更新」的主力专题被挤下书架：
    #   1) 大专题（份数 >= BIG_FAMILY_DOCS）优先，按最近更新排 —— 这些是主力内容，
    #      比如停更了一阵的日报，261 份也不能从书架消失
    #   2) 其余按最近更新排，填满剩余位置
    # 长期不动的零星小专题自然沉底，只在侧栏「专题」目录里出现。
    BIG_FAMILY_DOCS = 20
    fams.sort(key=lambda x: (x["latest"], x["count"]), reverse=True)
    # 单篇专题不单独占一个书架分组。
    # 它们只有一份文档，摊开就是「一条分隔线 + 一行卡片」——
    # 13 个专题里 4 个是这样的，书架会读成「一堆只有一行的小节」。
    # 合并成「其他专题」用紧凑目录行展示（点进去仍是各自的专题页）。
    singles = [f for f in fams if f["count"] <= 1]
    fams = [f for f in fams if f["count"] > 1]
    big = [f for f in fams if f["count"] >= BIG_FAMILY_DOCS]
    small = [f for f in fams if f["count"] < BIG_FAMILY_DOCS]
    fams = (big + small)[:HOME_FAMILY_LIMIT]
    total_fams = len(big) + len(small) + len(singles)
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
                f"SELECT substring(created_at,1,7) m, COUNT(*) c FROM docs "
                f"WHERE family=? AND {db.ALIVE} GROUP BY 1 ORDER BY 1 DESC LIMIT 24",
                (f["key"],))]
        f.pop("nm", None)
        f.pop("latest", None)
    # 未归专题的文档也要在书架出现（之前 family<>'' 把它们全过滤掉了）
    orphan = db.q1(
        f"SELECT COUNT(*) c FROM docs WHERE (family='' OR family IS NULL) AND {db.ALIVE}"
        + ("" if _admin else
           " AND NOT EXISTS (SELECT 1 FROM families f WHERE f.id = docs.family_id "
           "AND COALESCE(f.visibility,'internal')='admin_only')"))
    if orphan and orphan["c"]:
        fam.append({"key": "", "count": orphan["c"], "orphan": True})
    # 最近阅读必须按用户过滤。
    # 之前这里没有 user_id 条件，会读到所有人的进度 —— 首页会显示别人读过的文档，
    # 属于跨用户信息泄露（虽然只是标题，但也是泄露）。
    me_row = _current_user(request) or {}
    # 必须带 d.ext：书架上「继续阅读」那几张卡也要显示带扩展名的标题
    # （display_title 由 ext 算出，漏了它就只能回落到不带后缀的 title，
    #  导致同一排里有的卡片有 .md、有的没有 —— 2026-12-22 实测踩到）
    # 同样必须排除回收站（见 /api/progress 处的说明）
    prog = db.q("SELECT p.doc_id, p.page, p.pct, d.title, d.ext, d.kind, "
                "d.page_count, d.thumb "
                "FROM progress p JOIN docs d ON d.id=p.doc_id "
                f"WHERE p.user_id=? AND {db.ALIVE} "
                "ORDER BY p.updated_at DESC LIMIT 6", (me_row.get("id") or "",))
    # 这条走的是裸 SQL，没经过 row_to_doc，display_title 要自己补
    for _r in prog:
        _r["display_title"] = db._with_ext(_r.get("title") or "", _r.get("ext") or "")
    return out({"stats": st, "recent": recent, "families": fam,
                "families_more": [{"id": f["id"], "key": f["key"], "count": f["count"]}
                                  for f in singles],
                "families_total": total_fams,
                "progress": [dict(x) for x in prog]})


# ---------------- 合集 ----------------

@app.get("/api/collections")
def collections(request: Request):
    """我的合集。

    之前没有用户过滤 —— 任何人能看到并删除别人的合集，
    属于跨用户数据泄露。现在按 user_id 隔离。
    """
    me_row = _current_user(request) or {}
    uid = me_row.get("id") or ""
    rows = db.q("SELECT c.*, (SELECT COUNT(*) FROM collection_docs cd WHERE cd.collection_id=c.id) n "
                "FROM collections c WHERE COALESCE(c.user_id,'')=? "
                "ORDER BY c.created_at DESC", (uid,))
    items = []
    for r in rows:
        d = dict(r)
        d["docs"] = [db.row_to_doc(x) for x in db.q(
            "SELECT d.* FROM docs d JOIN collection_docs cd ON cd.doc_id=d.id "
            f"WHERE cd.collection_id=? AND {db.ALIVE} "
            "ORDER BY cd.seq, d.created_at", (r["id"],))]
        items.append(d)
    return out({"items": items})


@app.post("/api/collections")
def collection_create(request: Request, payload: dict = Body(...)):
    me_row = _current_user(request) or {}
    cid = db.new_id()
    db.ex("INSERT INTO collections(id,name,note,user_id,created_at) VALUES(?,?,?,?,?)",
          (cid, payload.get("name") or "未命名合集", payload.get("note", ""),
           me_row.get("id") or "", db.now()))
    return out({"id": cid})


def _own_doc(row: dict, me_row: dict, *, perm: str = "") -> None:
    """文档归属校验：自己的随便管，别人的要特权。

    两档判断：
      · 是本人上传的 → 放行（不需要任何额外权限位）
      · 不是本人的 → 要求 manage（改元数据/分享）或 perm 指定的权限

    为什么这样分：权限位是全局的（有 delete = 能删所有文档），
    但普通用户删不掉自己刚传错的文件显然不合理 —— 回收站正是
    为「手滑」设计的，如果删除本身要管理员权限，回收站就没意义了。

    没有 owner_id 的老文档（v1 迁移来的）视为公共：
    有对应权限位的人都能操作，否则这批文档谁也管不了。
    """
    owner = (row.get("owner_id") or "").strip()
    if not owner:
        return                      # 无归属 = 公共文档，放行
    if owner == (me_row.get("id") or ""):
        return                      # 自己的东西自己管
    if users.has_perm(me_row, "manage"):
        return
    if perm and users.has_perm(me_row, perm):
        return
    raise HTTPException(403, "只能操作自己上传的文档")


def _own_collection(cid: str, request: Request) -> dict:
    """校验合集属于当前用户（管理员可操作全部）。"""
    me_row = _current_user(request) or {}
    row = db.q1("SELECT * FROM collections WHERE id=?", (cid,))
    if not row:
        raise HTTPException(404, "合集不存在")
    if (row.get("user_id") or "") != (me_row.get("id") or "") \
            and not users.has_perm(me_row, "manage"):
        raise HTTPException(403, "只能操作自己的合集")
    return row


@app.post("/api/collections/{cid}/docs")
def collection_add(cid: str, request: Request, payload: dict = Body(...)):
    _own_collection(cid, request)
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
def collection_remove(cid: str, doc_id: str, request: Request):
    _own_collection(cid, request)
    db.ex("DELETE FROM collection_docs WHERE collection_id=? AND doc_id=?", (cid, doc_id))
    return out({"removed": True})


@app.delete("/api/collections/{cid}")
def collection_delete(cid: str, request: Request):
    _own_collection(cid, request)
    db.ex("DELETE FROM collection_docs WHERE collection_id=?", (cid,))
    db.ex("DELETE FROM collections WHERE id=?", (cid,))
    return out({"deleted": True})


# ---------------- 专题（family）----------------
#
# 权限模型：策展型容器 + 开放贡献
#   · 建 / 改名 / 改元信息 / 归档 / 删除 / 调顺序 → 仅管理员（manage）
#   · 查看、往已有专题上传、打标签         → 登录即可
#
# 为什么把「建」收这么紧：专题原来是个自由文本框（留空自动归组），
# 传一份 GB/T 标准就自动冒出「GB/T35273」专题、传一个测试文件就多一个「测试」。
# 这类单篇伪专题没有归档价值，只会把侧栏和书架稀释掉。
# 收掉「建」之后，垃圾专题从源头上就不会再产生。

@app.get("/api/families")
def families_list(request: Request, kind: str = "", q: str = "",
                  archived: int = 0):
    me_row = _current_user(request) or {}
    admin = users.has_perm(me_row, "manage")
    items = families.list_all(include_archived=bool(archived), kind=kind, admin=admin, q=q)
    return out({"items": items, "summary": families.summary(admin=admin) if admin else None})


@app.get("/api/families/{fid}")
def family_detail(fid: str, request: Request, sort: str = "", limit: int = 60,
                  offset: int = 0, month: str = ""):
    me_row = _current_user(request) or {}
    admin = users.has_perm(me_row, "manage")
    fam = families.get(fid)
    if not fam:
        raise HTTPException(404, "专题不存在")
    if not families.can_see(fam, admin=admin):
        raise HTTPException(403, "无权查看该专题")
    srt = sort or ("manual" if fam["sort_mode"] == "manual" else "created")
    body = families.docs(fid, limit=min(limit, 200), offset=offset, sort=srt, month=month)
    return out({"family": fam, "total": body["total"], "docs": body["docs"],
                "months": body["months"], "can_edit": admin})


@app.post("/api/families")
def family_create(request: Request, payload: dict = Body(...)):
    me_row = _require(request, "manage")
    try:
        r = families.create(
            payload.get("name") or "",
            kind=str(payload.get("kind") or "misc"),
            description=str(payload.get("description") or ""),
            lecturer=str(payload.get("lecturer") or ""),
            owner_id=me_row["id"],
            visibility=str(payload.get("visibility") or "internal"),
            allow_member_share=bool(payload.get("allow_member_share", True)),
        )
    except families.FamilyError as e:
        raise HTTPException(400, str(e))
    audit.log(audit.UPDATE, user_row=me_row, target_type="family", target_id=r["id"],
              target_name=r["name"], ip=_client_ip(request), detail="新建专题")
    return out(r)


@app.post("/api/families/{fid}/update")
def family_update(fid: str, request: Request, payload: dict = Body(...)):
    me_row = _require(request, "manage")
    try:
        r = families.update(fid, payload)
    except families.FamilyError as e:
        raise HTTPException(400, str(e))
    audit.log(audit.UPDATE, user_row=me_row, target_type="family", target_id=fid,
              target_name=r.get("name") or "", ip=_client_ip(request),
              detail="修改专题 " + ",".join(k for k in payload.keys()))
    return out(r)


@app.delete("/api/families/{fid}")
def family_delete(fid: str, request: Request, mode: str = "unbind"):
    """删除专题。

    mode=unbind（默认）：文档保留，只解绑 → 回「未归类」。
        专题是容器，删容器不该连内容一起毁 —— 这是安全的默认值。
    mode=purge：文档一并进回收站（仍可 30 天内恢复）。
    """
    me_row = _require(request, "manage")
    try:
        r = families.remove(fid, mode=mode)
    except families.FamilyError as e:
        raise HTTPException(400, str(e))
    audit.log(audit.DELETE, user_row=me_row, target_type="family", target_id=fid,
              target_name=r["name"], ip=_client_ip(request),
              detail=f"删除专题 mode={r['mode']} 含 {r['docs']} 份文档")
    return out(r)


@app.post("/api/families/{fid}/bind")
def family_bind(fid: str, request: Request, payload: dict = Body(...)):
    """把文档移入/移出专题（管理员才能移别人传的）。"""
    me_row = _require(request, "upload")
    ids = payload.get("ids") or ([payload.get("doc_id")] if payload.get("doc_id") else [])
    ids = [i for i in ids if i]
    if not ids:
        raise HTTPException(400, "请选择文档")
    admin = users.has_perm(me_row, "manage")
    done, denied = 0, []
    for did in ids:
        row = db.doc_by_id(did)
        if not row:
            continue
        # 归属：自己的随便移；别人的要 manage
        owner = (row.get("owner_id") or "").strip()
        if owner and owner != me_row["id"] and not admin:
            denied.append(row.get("title") or did)
            continue
        try:
            families.bind(did, fid)
            done += 1
        except families.FamilyError:
            denied.append(row.get("title") or did)
    if done:
        audit.log(audit.UPDATE, user_row=me_row, target_type="family", target_id=fid,
                  ip=_client_ip(request), detail=f"移入专题 {done} 份")
    return out({"done": done, "denied": denied})


@app.post("/api/families/{fid}/reorder")
def family_reorder(fid: str, request: Request, payload: dict = Body(...)):
    me_row = _require(request, "manage")
    if not families.raw(fid):
        raise HTTPException(404, "专题不存在")
    n = families.reorder(fid, payload.get("ids") or [])
    return out({"done": n})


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
        # 逐份校验归属：自己的直接删，别人的要 delete 权限。
        # 不能整体判一次 —— 一批里可能既有自己的也有别人的。
        me_row = _require(request, "view")
        can_del_others = users.has_perm(me_row, "delete")
        denied = []
        deleted: list[dict] = []
        for i in ids:
            row = db.doc_by_id(i)
            if not row:
                continue
            owner = (row.get("owner_id") or "").strip()
            mine = (not owner) or owner == (me_row.get("id") or "")
            if not mine and not can_del_others and not users.has_perm(me_row, "manage"):
                denied.append(row.get("title") or i)
                continue
            service.delete_doc(i)
            deleted.append(row)

        # 批量删除必须逐份记审计。
        #
        # 之前这里一行审计都没有 —— 单份删除（doc_delete）记了，
        # 批量删除漏了，于是「谁在什么时候删了什么」这条链路有个缺口。
        # 2026-12-22 实测撞到：一份文档 12:53 进了回收站，
        # audit_logs 里查不到任何 delete 记录，只能靠 docs.deleted_at 猜。
        # 批量删除恰恰是最需要留痕的操作（一次能删一批）。
        for row in deleted:
            audit.log(audit.DELETE, user_row=me_row, target_type="doc",
                      target_id=row.get("id") or "",
                      target_name=row.get("title") or "",
                      ip=_client_ip(request),
                      detail=f"批量删除（移入回收站，"
                             f"{service.trash_keep_days()} 天内可恢复）"
                             f" 大小 {row.get('size') or 0} 字节")

        if denied:
            return out({"done": len(deleted), "denied": denied})
        return out({"done": len(deleted)})

    # 其余动作都是「改元数据 / 加合集」，属于上传权限范畴
    me_row = _require(request, "upload")
    # 逐份校验归属：和 delete 分支同一套规则。
    # 审查实测：普通用户能 bulk 改别人上传的文档（family / tags / batch 都改得掉）——
    # 只有 delete 分支做了归属校验，其余动作漏了，这是个真实的越权。
    _allows = users.has_perm(me_row, "manage")
    _mine = (me_row.get("id") or "")
    _denied = [r.get("title") or i for i in ids
               for r in [db.doc_by_id(i)] if r
               and (r.get("owner_id") or "").strip()
               and (r.get("owner_id") or "").strip() != _mine
               and not _allows]
    if _denied:
        raise HTTPException(403, "只能操作自己上传的文档：" + "、".join(_denied[:5]))

    if action == "collection":
        # 加别人的合集也是越权：先校验归属
        _own_collection(val, request)
        seq = db.q1("SELECT COALESCE(MAX(seq),0) s FROM collection_docs WHERE collection_id=?", (val,))
        n = 1
        for i in ids:
            db.ex("INSERT INTO collection_docs(collection_id,doc_id,seq) VALUES(?,?,?) "
                  "ON CONFLICT (collection_id,doc_id) DO NOTHING",
                  (val, i, (seq["s"] if seq else 0) + n))
            n += 1
        return out({"done": len(ids)})
    # ---- 归入专题：走实体绑定，不接受自由文本 ----
    #
    # 以前这是 UPDATE docs SET family='随便一个名字'。专题实体化后那么干会造出
    # 「文档的 family 叫 X，但没有专题叫 X」的孤儿：专题页看不到、侧栏也看不到，
    # 文档从界面上直接蒸发。所以这里只接受 family_id（value）或者值里有
    # 对应 families 行的名字；空字符串 = 取消归类。
    if action == "family":
        fid = str(val or "").strip()
        if fid:
            fam = families.raw(fid)
            if not fam:
                fam = families.by_name(fid)
            if not fam:
                raise HTTPException(400, "专题不存在，请先到专题页创建")
            fid = fam["id"]
        n = 0
        for i in ids:
            row = db.doc_by_id(i)
            if not row:
                continue
            try:
                families.bind(i, fid)
                n += 1
            except families.FamilyError:
                continue
        return out({"done": n})

    field = {"batch": "batch"}.get(action)
    for i in ids:
        if field:
            # 回收站里的文档不该被批量改属性（改了也是白改，恢复后还带着）
            db.ex(f"UPDATE docs SET {field}=?, updated_at=? WHERE id=? AND {db.ALIVE}",
                  (val, db.now(), i))
        else:
            # 标签是追加合并，不是覆盖
            new_tags = [t.strip() for t in re.split(r"[,，;；]", str(val)) if t.strip()]
            row = db.q1(f"SELECT tags FROM docs WHERE id=? AND {db.ALIVE}", (i,))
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


def _agent_guard(request, key: str = "") -> dict:
    """校验智能体令牌，返回身份。

    身份里带 user_id —— 这样调用记录能归到具体用户，
    用户也只能看到自己的记录（管理员除外）。
    """
    ident = agent.authenticate(request.headers, key)
    if not ident:
        agent.log("denied", ip=_client_ip(request),
                  agent=(request.headers.get("user-agent") or "")[:80],
                  status="denied", detail=request.url.path)
        raise HTTPException(401, "令牌无效或已过期；请重新生成")
    return ident


def _agent_uid(ident: dict) -> str:
    return (ident or {}).get("user_id") or ""


def _agent_tok(ident: dict) -> dict:
    """调用记录里要落的两列：令牌 id 与快照名。

    返回 dict 而不是两个函数：调用点写成 **agent._agent_tok(ident) 就行，
    少写一遍参数名，也不容易漏。
    兼容 key 没有令牌行 —— token_id 留空，落进 legacy 记录。
    """
    ident = ident or {}
    return {"token_id": ident.get("token_id") or "",
            "token_name": ident.get("token_name") or ""}


def _agent_label(ident: dict) -> str:
    return ((ident or {}).get("nickname") or (ident or {}).get("username") or "")[:80]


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
    """给前端展示用的元信息：接口清单 + 令牌有效期说明。"""
    base = public_base(request)
    me_row = _current_user(request)
    my_tokens = tokens.list_for_user(me_row["id"]) if me_row else []
    return out({
        "base": base,
        "default_days": tokens.DEFAULT_DAYS,
        "max_days": tokens.MAX_DAYS,
        "has_token": any(not t["expired"] and t["enabled"] for t in my_tokens),
        "endpoints": [
            {"method": "POST", "path": "/api/agent/search", "desc": "检索（结果已相关度重排）"},
            {"method": "GET", "path": "/api/agent/doc/{id}", "desc": "读全文"},
            {"method": "GET", "path": "/api/agent/doc/{id}/download", "desc": "下载原件"},
            {"method": "POST", "path": "/api/agent/upload", "desc": "上传入库"},
        ],
    })


@app.get("/api/agent/key")
def agent_key_show(request: Request):
    """已废弃。

    以前这里直接返回全站唯一的 agent key，任何人打开就能拿到 ——
    那是个匿名后门（能检索、能下载、能上传）。
    现在改为一人一令牌、带有效期、可吊销，请用 /api/agent/tokens。
    """
    me_row = _current_user(request)
    if not me_row:
        raise HTTPException(401, "未登录")
    return out({
        "deprecated": True,
        "msg": "请改用 /api/agent/tokens 生成你自己的令牌（默认 90 天有效期）",
        "tokens_url": req_prefix(request) + "/api/agent/tokens",
    })


@app.post("/api/agent/search")
async def agent_search(request: Request, key: str = ""):
    ident = _agent_guard(request, key)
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
              detail=f"mode={mode} limit={limit}", user_id=_agent_uid(ident),
              **_agent_tok(ident))
    return out({"q": q, "total": r.get("total", 0), "ms": ms,
                "terms": r.get("terms") or [], "docs": docs})


@app.get("/api/agent/doc/{doc_id}")
def agent_doc(doc_id: str, request: Request, key: str = ""):
    ident = _agent_guard(request, key)
    row = db.doc_by_id(doc_id)
    if not row:
        agent.log("read", doc_id=doc_id, status="404",
                  agent=_agent_name(request), ip=_client_ip(request),
                  user_id=_agent_uid(ident), **_agent_tok(ident))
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
              agent=_agent_name(request), ip=_client_ip(request),
              detail=d.get("title", "")[:80], user_id=_agent_uid(ident),
              **_agent_tok(ident))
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
    ident = _agent_guard(request, key)
    row = db.doc_by_id(doc_id)
    if not row:
        raise HTTPException(404, "文档不存在")

    agent.log("download", doc_id=doc_id, agent=_agent_name(request),
              ip=_client_ip(request), detail=row.get("title", "")[:80],
              user_id=_agent_uid(ident), **_agent_tok(ident))
    # 人的审计也要记一笔：agent 下载也算「谁下载过」
    if ident.get("user_id"):
        audit.log(audit.DOWNLOAD, user_id=ident["user_id"],
                  username=ident.get("username", ""),
                  target_type="doc", target_id=doc_id,
                  target_name=row.get("title", ""), ip=_client_ip(request),
                  ua=_agent_name(request), detail="via agent")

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
    ident = _agent_guard(request, key)
    uid = _agent_uid(ident)
    results = []
    for f in files or []:
        name = f.filename or "未命名"
        try:
            res = service.save_upload(name, f.file,
                                      {"family": family, "batch": batch,
                                       "tags": tags, "kind": kind, "owner_id": uid})
            results.append(res)
            agent.log("upload", doc_id=res.get("id", ""), agent=_agent_name(request),
                      ip=_client_ip(request), status="dup" if res.get("duplicate") else "ok",
                      detail=name[:80], user_id=uid, **_agent_tok(ident))
            if uid:
                audit.log(audit.UPLOAD, user_id=uid, username=ident.get("username", ""),
                          target_type="doc", target_id=res.get("id", ""),
                          target_name=name[:200], ip=_client_ip(request),
                          ua=_agent_name(request), detail="via agent")
        except Exception as e:
            results.append({"error": f"{name}: {e}"})
            agent.log("upload", agent=_agent_name(request), ip=_client_ip(request),
                      status="error", detail=f"{name[:40]}: {e}"[:200], user_id=uid,
                      **_agent_tok(ident))
    return out({"files": results})


@app.get("/api/agent/calls")
def agent_calls(request: Request, limit: int = 50):
    """调用记录。

    普通用户只看自己的；管理员用 ?all=1 看全站（系统管理里的审计页）。
    这条隔离是硬要求：调用记录里带着检索词和文档标题，
    不能让 A 用户看到 B 用户在查什么。
    """
    me_row = _current_user(request)
    if not me_row:
        raise HTTPException(401, "未登录")
    is_admin = users.has_perm(me_row, "manage")
    want_all = request.query_params.get("all") in ("1", "true", "yes")
    if want_all and is_admin:
        return out(agent.recent(min(limit, 500)))
    return out(agent.recent(min(limit, 200), user_id=me_row["id"]))


@app.delete("/api/agent/calls")
def agent_calls_clear(request: Request):
    me_row = _current_user(request)
    if not me_row:
        raise HTTPException(401, "未登录")
    if request.query_params.get("all") in ("1", "true", "yes") \
            and users.has_perm(me_row, "manage"):
        agent.clear()
    else:
        agent.clear(me_row["id"])
    return out({"ok": True})


# ---------------- 智能体令牌（一人一 token，带有效期） ----------------

@app.get("/api/agent/tokens")
def agent_tokens_list(request: Request):
    me_row = _current_user(request)
    if not me_row:
        raise HTTPException(401, "未登录")
    is_admin = users.has_perm(me_row, "manage")
    want_all = request.query_params.get("all") in ("1", "true", "yes")
    if want_all and is_admin:
        # legacy_calls：没记令牌的历史调用条数。令牌页底部用它显示
        # 「未归属令牌的历史调用（N 条）」入口 —— 那些记录不属于任何令牌，
        # 不进令牌筛选，但也得有个地方能看，否则永远查不到。
        legacy = db.q1("SELECT COUNT(*) c FROM agent_calls WHERE token_id=''") or {"c": 0}
        return out({"items": tokens.list_for_user(""), "default_days": tokens.DEFAULT_DAYS,
                    "max_days": tokens.MAX_DAYS, "legacy_calls": int(legacy["c"])})
    return out({"items": tokens.list_for_user(me_row["id"]),
                "default_days": tokens.DEFAULT_DAYS, "max_days": tokens.MAX_DAYS})


@app.get("/api/agent/tokens/{tid}/calls")
def agent_token_calls(tid: str, request: Request, kind: str = "", days: int = 0,
                      limit: int = 50, offset: int = 0):
    """某个令牌的调用记录。

    manage 可以看任何人的；普通用户只能看自己的令牌 ——
    调用记录里带检索词和文档标题，不能让人拿别人的令牌 id 当探针。
    令牌被吊销后（行已删）管理员仍可查：记录里存了 token_id 快照，
    页面标题用 token_name 兜底。
    """
    me_row = _current_user(request)
    if not me_row:
        raise HTTPException(401, "未登录")
    is_admin = users.has_perm(me_row, "manage")
    if not is_admin:
        row = db.q1("SELECT user_id FROM agent_tokens WHERE id=?", (tid,))
        if not row or row.get("user_id") != me_row["id"]:
            raise HTTPException(403, "只能查看自己令牌的调用记录")
    r = agent.calls_by_token(tid, kind=kind, days=days,
                             limit=min(limit, 200), offset=offset)
    return out(r)


@app.get("/api/admin/calls/legacy")
def admin_calls_legacy(request: Request, kind: str = "", days: int = 0,
                       limit: int = 50, offset: int = 0):
    """没记令牌的旧调用（兼容 key 时代 / 加字段之前）。

    只有管理员能看：这些记录不属于任何令牌，混进令牌页会误导人。
    """
    _require(request, "manage")
    return out(agent.legacy_calls(kind=kind, days=days,
                                  limit=min(limit, 200), offset=offset))


@app.post("/api/agent/tokens")
async def agent_tokens_create(request: Request):
    """签发令牌。明文只在这一次返回。默认 90 天。"""
    me_row = _current_user(request)
    if not me_row:
        raise HTTPException(401, "未登录")
    body = await request.json()
    try:
        # days 允许 0（永久），这里不能写 `or DEFAULT_DAYS`，否则 0 会被吞掉
        raw_days = body.get("days")
        days = tokens.DEFAULT_DAYS if raw_days in (None, "") else int(raw_days)
        row = tokens.create(me_row["id"],
                            name=str(body.get("name") or ""), days=days)
    except Exception as e:
        raise HTTPException(400, str(e))
    audit.log(audit.TOKEN_CREATE, user_row=me_row,
              target_type="token", target_id=row["id"],
              target_name=row.get("name") or "",
              ip=_client_ip(request),
              detail=f"有效期 {row['days']} 天" if not row["permanent"] else "永久")
    return out(row)


@app.delete("/api/agent/tokens/{tid}")
def agent_tokens_revoke(tid: str, request: Request):
    me_row = _current_user(request)
    if not me_row:
        raise HTTPException(401, "未登录")
    is_admin = users.has_perm(me_row, "manage")
    # 管理员可吊销任何人的；普通用户只能吊销自己的
    ok = tokens.revoke(tid, "" if is_admin else me_row["id"])
    if not ok:
        raise HTTPException(404, "令牌不存在")
    audit.log(audit.TOKEN_REVOKE, user_row=me_row,
              target_type="token", target_id=tid, ip=_client_ip(request))
    return out({"revoked": True})


@app.post("/api/agent/tokens/{tid}/toggle")
async def agent_tokens_toggle(tid: str, request: Request):
    me_row = _current_user(request)
    if not me_row:
        raise HTTPException(401, "未登录")
    body = await request.json()
    if not tokens.set_enabled(tid, bool(body.get("enabled"))):
        raise HTTPException(404, "令牌不存在")
    return out({"ok": True})


# ---------------- 默认令牌：重置 ----------------
# 前端不再要求「手动生成令牌」，提示词里自带。
# 所以这里只保留一个「重置」入口：怀疑泄露时点一下，旧令牌立即失效。

@app.post("/api/agent/tokens/rotate")
async def agent_tokens_rotate(request: Request):
    """重置我的默认令牌。旧令牌立即失效，下次取提示词就是新的。"""
    me_row = _current_user(request)
    if not me_row:
        raise HTTPException(401, "未登录")
    if not tokens.rotate_default(me_row["id"]):
        raise HTTPException(404, "用户不存在")
    audit.log(audit.TOKEN_REVOKE, user_row=me_row, target_type="token",
              target_name="默认令牌", ip=_client_ip(request),
              detail="重置（旧令牌立即失效）")
    d = tokens.default_token(me_row["id"])
    return out({"rotated": True, "expires_at": d.get("expires_at") if d else None})


@app.get("/api/agent/prompt")
def agent_prompt(request: Request):
    """提示词 —— **自动带上该用户自己的令牌**。

    设计变化（佳瑞 2026-12-22）：
    不再要求用户先手动点「生成令牌」，点开面板就有、复制即用。
    令牌是派生出来的（HMAC(密钥, 用户id+版本)），所以每次都能重新算出来，
    库里不存明文。撤销走 /api/agent/tokens/rotate。

    风险与对策：提示词会带着真令牌，截图/转发就等于泄露。所以：
      · 提示词**开头第一行**写明「这段文字里有你的访问令牌，别外传」
      · 「系统管理 → 令牌」里可以一键重置，旧令牌立即失效
    """
    base = public_base(request)
    me_row = _current_user(request)
    if not me_row:
        raise HTTPException(401, "未登录")

    d = tokens.default_token(me_row["id"])
    if not d or not d.get("token"):
        # 账号被停用之类：不发明文，提示词里留占位符
        return out({"prompt": agent.instruction(base, token="<账号不可用，请联系管理员>"),
                    "base": base, "token_ready": False})

    prompt = agent.instruction(base, token=d["token"])
    # 顶部加一行显眼的警示（放最前面，因为提示词经常被整段复制/截图）
    warn = ("【重要】这段文字里包含你的专属访问令牌，等同于密码。"
            "只粘贴给你自己的智能体，不要发到群里或截图外传。"
            "如果怀疑泄露，去「系统管理 → 令牌」点重置，旧令牌会立即失效。\n\n")
    return out({
        "prompt": warn + prompt,
        "base": base,
        "token_ready": True,
        "expires_at": d.get("expires_at"),
        "days": d.get("days"),
    })


# ---------------- 分享 ----------------

@app.post("/api/doc/{doc_id}/share")
def share_create(doc_id: str, request: Request, payload: dict = Body(default={})):
    """创建分享。

    支持两种范围：
      scope=doc（默认）  分享这一份
      scope=family       分享整个专题 —— 一个系列的文档都能被看到
    """
    me_row = _require(request, "share")
    _row = db.doc_by_id(doc_id)
    if _row:
        _own_doc(_row, me_row)
    scope = str(payload.get("scope") or "doc").strip()

    # 专题分享要尊重 allow_member_share：
    # 管理员把某个专题的这个开关关掉，就是不想让别人替它发外链。
    # 之前这个字段只写在库里、界面上有开关，但后台从来不读 ——
    # 关掉之后普通用户照样能分享整个专题，等于开关是装饰。
    if scope == "family":
        _fid = str(payload.get("family_id") or "").strip()
        _fam = families.raw(_fid) if _fid else families.by_name(
            str(payload.get("family") or "").strip())
        if _fam and not users.has_perm(me_row, "manage") \
                and int(_fam.get("allow_member_share") or 0) != 1:
            raise HTTPException(403, "这个专题不允许成员分享，请联系管理员")

    try:
        r = share.create(
            doc_id,
            days=int(payload.get("days") or 0),
            password=(payload.get("password") or "").strip(),
            max_downloads=int(payload.get("max_downloads") or 0),
            note=(payload.get("note") or "").strip()[:200],
            created_by=me_row["id"],
            scope=scope,
            family=str(payload.get("family") or "").strip(),
            family_id=str(payload.get("family_id") or "").strip(),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit.log(audit.SHARE_CREATE, user_row=me_row, target_type="doc", target_id=doc_id,
              target_name=(f"专题:{r['family']}" if r.get("scope") == "family"
                           else (db.doc_by_id(doc_id) or {}).get("title", "")),
              ip=_client_ip(request),
              detail=f"范围={r['scope']} 有效期={'永久' if not r.get('expires_at') else r['expires_at']}")
    return out(r)


@app.get("/api/doc/{doc_id}/shares")
def share_list_for_doc(doc_id: str):
    return out({"items": share.list_for_doc(doc_id)})


@app.get("/api/shares")
def share_list(request: Request, all: int = 0):
    """分享列表。普通用户只看自己创建的；管理员可 all=1 看全站。"""
    me_row = _current_user(request)
    if not me_row:
        raise HTTPException(401, "未登录")
    if all and users.has_perm(me_row, "manage"):
        return out({"items": share.list_all(limit=500)})
    return out({"items": share.list_all(limit=500, created_by=me_row["id"])})


@app.get("/api/shares/{sid}/visits")
def share_visits(sid: str, request: Request):
    """某个分享的访问记录：谁在什么时候看过。"""
    me_row = _current_user(request)
    if not me_row:
        raise HTTPException(401, "未登录")
    row = db.q1("SELECT * FROM shares WHERE id=?", (sid,))
    if not row:
        raise HTTPException(404, "分享不存在")
    if row.get("created_by") != me_row["id"] and not users.has_perm(me_row, "manage"):
        raise HTTPException(403, "只能查看自己创建的分享")
    return out({"items": share.visits(sid), "share": share._row_out(dict(row), with_title=True)})


@app.delete("/api/shares/{sid}")
def share_revoke(sid: str, request: Request):
    me_row = _require(request, "share")
    row = db.q1("SELECT * FROM shares WHERE id=?", (sid,))
    if not row:
        raise HTTPException(404, "分享不存在")
    if row.get("created_by") != me_row["id"] and not users.has_perm(me_row, "manage"):
        raise HTTPException(403, "只能撤销自己创建的分享")
    if not share.revoke(sid):
        raise HTTPException(404, "分享不存在")
    audit.log(audit.SHARE_REVOKE, user_row=me_row, target_type="doc",
              target_id=row.get("doc_id") or "", target_name=row.get("token") or "",
              ip=_client_ip(request))
    return out({"revoked": True})


def _share_live(token: str, *, downloads: bool = False) -> dict:
    """取分享行并做「还活着吗」检查（存在 / 未过期 / 未吊销）。

    downloads=True 时再判下载次数 —— 次数只约束下载，不该挡住在线浏览
    （旧行为：次数用完后阅读页也应该还能打开）。
    """
    row = share.get_by_token(token)
    if not row:
        raise HTTPException(404, "链接不存在或已失效")
    if share.is_expired(row) or int(row.get("revoked") or 0) == 1:
        raise HTTPException(410, "链接不存在或已失效")
    if downloads and row["max_downloads"] and row["downloads"] >= row["max_downloads"]:
        raise HTTPException(410, "下载次数已用完")
    return row


def _share_has_access(row: dict, request: Request, password: str = "") -> bool:
    """这次请求有没有打开这份分享的权限：密码凭证 cookie 或明文密码。"""
    return share.verify_gate(
        dict(row),
        cookie=request.cookies.get(share.cookie_name(row["token"]), ""),
        password=password,
    )


def _share_deny_if_locked(row: dict, request: Request, password: str = "") -> None:
    if not _share_has_access(row, request, password):
        raise HTTPException(403, "请输入提取密码")


@app.get("/s/{token}", response_class=HTMLResponse)
def share_page(token: str, request: Request):
    """分享落地页：单份文档 → 下载/在线看；专题 → 像压缩包一样列出全部内容。"""
    html = open(os.path.join(STATIC_DIR, "share.html"), encoding="utf-8").read()
    html = _localize(html, request)
    html = html.replace("__PREFIX__", req_prefix(request)).replace("__TOKEN__", token)
    for asset in ("static/app.css", "static/js/share.js", "static/js/i18n.js",
                  "static/js/i18n.%s.js" % i18n.current_lang()):
        html = html.replace(asset + '"', asset + "?v=" + _asset_ver(asset) + '"')
    resp = HTMLResponse(html)
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/s/{token}/view", response_class=HTMLResponse)
def share_view(token: str, request: Request, doc: str = ""):
    """分享链接的「浏览」入口：复用阅读页，但不需要登录。

    不把 token 塞进 /r/{id} 的路径里，是因为那样还得为它单独开口子；
    放在 /s/ 前缀下天然属于公开路径，且能明确绑定到这一份文档。

    专题分享时 `?doc=<id>` 指定看哪一份（必须是这个专题里的）；
    不传就看代表文档（专题里最早入库的那份）。
    """
    row = _share_live(token)
    if row["password_hash"]:
        # 有密码的分享：必须有 verify 种下的访问凭证才放行。
        # 原来这里是无条件 302 回落地页（注释写着「验证后再跳到这里」，
        # 但当时根本没有「已通过验证」的状态可查）—— 结果输入正确密码后
        # 点「在线浏览」会在两个页面之间无限 302 循环，用户看到的就是
        # 「无法预览」。凭证机制补上后这条路径才真正走得通。
        ok = share.check_access_value(token, request.cookies.get(share.cookie_name(token), ""))
        if not ok:
            return RedirectResponse(f"{req_prefix(request)}/s/{token}", status_code=302)

    did = (doc or "").strip() or row["doc_id"]
    if not share.allows_doc(dict(row), did):
        raise HTTPException(404, "这份文档不在分享里")
    doc_row = db.doc_by_id(did)
    if not doc_row:
        raise HTTPException(404, "文档已被删除")

    # 记一次访问：谁（ip/ua）在什么时候看了这个分享
    share.record_visit(row, ip=_client_ip(request),
                       ua=(request.headers.get("user-agent") or "")[:200], action="view")

    html = open(os.path.join(STATIC_DIR, "reader.html"), encoding="utf-8").read()
    html = _localize(html, request)
    html = html.replace("__PREFIX__", req_prefix(request))
    html = html.replace('data-prefix="' + req_prefix(request) + '"',
                        'data-prefix="' + req_prefix(request) + '"'
                        ' data-share="' + token + '"'
                        ' data-doc="' + did + '"', 1)
    for asset in ("static/reader.css", "static/js/reader.js", "static/js/i18n.js",
                  "static/js/i18n.%s.js" % i18n.current_lang()):
        html = html.replace(asset + '"', asset + "?v=" + _asset_ver(asset) + '"')
    resp = HTMLResponse(html)
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _share_member_out(m: dict) -> dict:
    return {
        "id": m["id"], "title": m["title"], "kind": m.get("kind"),
        "size": m.get("size"), "page_count": m.get("page_count"),
        "ext": m.get("ext"), "created_at": m.get("created_at"),
        "display_title": db._with_ext(m["title"] or "", m.get("ext") or ""),
    }


@app.get("/api/s/{token}")
def share_info(token: str, request: Request, doc: str = ""):
    row = share.get_by_token(token)
    if not row:
        raise HTTPException(404, "链接不存在或已失效")
    scope = row.get("scope") or "doc"
    unlocked = _share_has_access(row, request)
    has_pw = bool(row["password_hash"])

    # 有密码且还没通过校验：不泄露专题内容清单（专题里有哪些文档也算内容）。
    # 代表文档的标题/类型仍给 —— 落地页要显示"你要打开的是什么"。
    locked = has_pw and not unlocked
    members = []
    if scope == "family" and not locked:
        members = [_share_member_out(m) for m in share.members_of(dict(row))]

    did = (doc or "").strip() or row["doc_id"]
    drow = db.doc_by_id(did) if share.allows_doc(dict(row), did) else None

    # 分享人（昵称优先）与分享时间：落地页一开头就要展示「谁什么时候分享的」。
    # 老数据 created_by 为空（v1 迁移过来的、后台代建的）→ 名字留空，时间照给。
    _creator = users.by_id(row.get("created_by") or "") or {}
    _creator_name = (_creator.get("nickname") or _creator.get("username") or "")

    return out({
        "token": token,
        "exists": True,
        "scope": scope,
        "family": row.get("family") or "",
        "created_by_name": _creator_name,
        "created_at": timeutil.fmt_ts(row.get("created_at")),
        "expired": share.is_expired(row),
        "has_password": has_pw,
        "unlocked": unlocked,
        "locked": locked,
        "max_downloads": row["max_downloads"],
        "downloads": row["downloads"],
        "views": row.get("views") or 0,
        "note": row["note"],
        "expires_at": timeutil.iso_ts(row.get("expires_at")),
        "permanent": row["expires_at"] is None,
        "doc": {
            "id": drow["id"], "title": drow["title"], "kind": drow["kind"],
            "size": drow["size"], "page_count": drow["page_count"],
            "ext": drow["ext"], "created_at": drow["created_at"],
            # 分享落地页也显示带扩展名的标题，和站内一致
            "display_title": db._with_ext(drow["title"] or "", drow.get("ext") or ""),
        } if drow else None,
        "members": members,
        "member_count": len(members) if members else (0 if locked else (1 if drow else 0)),
    })


@app.post("/api/s/{token}/verify")
def share_verify(token: str, request: Request, payload: dict = Body(default={})):
    """校验密码并返回下载直链；同时种下访问凭证。

    凭证的作用见 share.make_access 的注释 —— 没有它，
    「在线浏览」会在落地页和阅读页之间无限 302 循环（用户看到的就是
    「输入密码后无法预览」），而且 ?share= 参数能完全绕过密码读全文。
    """
    row, err = share.check_access(token, (payload.get("password") or "").strip())
    if err:
        raise HTTPException(403 if "密码" in err else 410, err)
    # 这里返回的是「服务端下载端点」，不是对象存储预签名直链。
    #
    # 为什么改：预签名直链一给出去就能反复下载（900 秒内无限次），
    # 而且不经过 /download 端点 → downloads 永远不涨 → max_downloads 形同虚设。
    # （佳瑞 2026-12-23 报「下载数量没有被限制住，随便下载」，根因就在这里。）
    # 端点会判次数、记一次下载、再 302 到对象存储，浏览器照常下载。
    try:
        share._doc_for(row)
        pv = f"{req_prefix(request)}/s/{token}/view"
    except ValueError as e:
        raise HTTPException(404, str(e))
    url = f"{req_prefix(request)}/api/s/{token}/download"

    resp = JSONResponse({"code": 0, "msg": "", "data": {"download": url, "preview": pv}})
    # 无密码的分享也种 —— 统一走「有凭证才能读」这一条路径，少一个分支少一个洞
    value = share.make_access(token, row.get("expires_at"))
    if value:
        resp.set_cookie(
            share.cookie_name(token), value,
            max_age=share.ACCESS_TTL,
            httponly=True, samesite="lax", path="/",
            secure=(request.headers.get("x-forwarded-proto") or "").split(",")[0].strip() == "https",
        )
    return resp


@app.get("/api/s/{token}/download")
def share_download(token: str, request: Request, password: str = Query(""), doc: str = Query("")):
    """下载单份文档。doc 为空 = 分享的代表文档（单文档分享就是它自己）。"""
    row = _share_live(token, downloads=True)
    _share_deny_if_locked(row, request, password)
    did = (doc or "").strip() or row["doc_id"]
    if not share.allows_doc(dict(row), did):
        raise HTTPException(404, "这份文档不在分享里")
    share.tally(token)
    share.record_visit(row, ip=_client_ip(request),
                       ua=(request.headers.get("user-agent") or "")[:200], action="download")
    try:
        return RedirectResponse(share.download_url(dict(row), did), status_code=302)
    except Exception as e:
        raise HTTPException(502, str(e))


@app.get("/api/s/{token}/zip")
def share_zip(token: str, request: Request, password: str = Query("")):
    """把专题分享里的全部文档打成一个 zip 下载（「整个压缩包」）。"""
    row = _share_live(token, downloads=True)
    _share_deny_if_locked(row, request, password)
    rows = [dict(x) for x in share.members_of(dict(row))][:500]
    if not rows:
        raise HTTPException(404, "这个分享里没有可下载的文档")
    tmpzip, names, total_bytes = _build_zip(rows)
    share.tally(token)
    share.record_visit(row, ip=_client_ip(request),
                       ua=(request.headers.get("user-agent") or "")[:200], action="download")
    stamp = time.strftime("%Y%m%d-%H%M")
    base = re.sub(r'[\\/:*?"<>|\r\n]+', " ", row.get("family") or "专题").strip()[:60]
    return _zip_response(tmpzip, f"{base}-{stamp}.zip")
