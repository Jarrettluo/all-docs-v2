"""分享：临时 / 永久链接、可选密码、下载次数限制。

设计：
  - 分享记录存 shares 表（token / doc_id / 过期时间 / 密码哈希 / 下载上限）
  - 访问 /s/{token} 时：校验过期 → 校验密码 → 校验次数 → 302 到对象存储预签名直链
  - 大文件不经过服务器，直连对象存储
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

from . import db, geoip, service, store, timeutil

TOKEN_LEN = 10
TOKEN_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"


def _hash_password(pw: str) -> str:
    """PBKDF2 加盐哈希（不引第三方库）。"""
    if not pw:
        return ""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, 100_000)
    return f"pbkdf2${salt.hex()}${dk.hex()}"


def _verify_password(pw: str, stored: str) -> bool:
    if not stored:
        return True
    try:
        _, salt_hex, dk_hex = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", (pw or "").encode("utf-8"),
                                 bytes.fromhex(salt_hex), 100_000)
        return hmac.compare_digest(dk.hex(), dk_hex)
    except Exception:
        return False


def _new_token() -> str:
    while True:
        t = "".join(secrets.choice(TOKEN_ALPHABET) for _ in range(TOKEN_LEN))
        if not db.q1("SELECT 1 FROM shares WHERE token=?", (t,)):
            return t


def create(doc_id: str, *, days: int = 0, password: str = "",
           max_downloads: int = 0, note: str = "", created_by: str = "",
           scope: str = "doc", family: str = "", family_id: str = "") -> dict:
    """创建分享。

    days=0 表示永久有效；max_downloads=0 表示不限次数。

    scope="doc"    分享单份文档（原有行为，doc_id 必填）
    scope="family" 分享整个专题 —— 一个系列的文档都能被看到。
                   family_id 是权威绑定（改名不断链），family 是名字快照。
                   没传 family_id 时按名字查一次，兼容旧调用。
    """
    scope = (scope or "doc").strip()
    if scope not in ("doc", "family"):
        raise ValueError("分享范围只能是 doc 或 family")

    if scope == "family":
        from . import families as _fam
        fid = (family_id or "").strip()
        row = _fam.raw(fid) if fid else None
        if row is None:
            name = (family or "").strip()
            if not name:
                raise ValueError("专题分享需要指定专题")
            row = _fam.by_name(name)
        if not row:
            raise ValueError("专题不存在")
        fid, family = row["id"], row["name"]
        members = db.q(f"SELECT id FROM docs WHERE family_id=? AND {db.ALIVE} "
                       "ORDER BY created_at", (fid,))
        if not members:
            raise ValueError("该专题下没有文档")
        doc_id = members[0]["id"]     # 落地页用第一份做代表
    else:
        if not db.doc_by_id(doc_id):
            raise ValueError("文档不存在")
        fid = ""

    sid = db.new_id()
    token = _new_token()
    expires = None
    if days and days > 0:
        expires = datetime.now(timezone.utc) + timedelta(days=days)
    db.ex(
        "INSERT INTO shares(id,token,doc_id,password_hash,expires_at,max_downloads,"
        "downloads,note,created_by,scope,family,family_id,views,created_at) "
        "VALUES(?,?,?,?,?,?,0,?,?,?,?,?,0,now())",
        (sid, token, doc_id, _hash_password(password), expires, max_downloads, note,
         created_by, scope, family, fid),
    )
    # expires_at 用带偏移的 ISO：前端 new Date() 解析后做差值是准的
    return {"id": sid, "token": token, "expires_at": timeutil.iso_ts(expires),
            "has_password": bool(password), "max_downloads": max_downloads,
            "scope": scope, "family": family, "family_id": fid}


def _row_out(r: dict, *, with_title: bool = False) -> dict:
    """把库里的 share 行转成前端结构。"""
    d = {
        "id": r["id"], "token": r["token"], "doc_id": r["doc_id"],
        "scope": r.get("scope") or "doc",
        "family": r.get("family") or "",
        "family_id": r.get("family_id") or "",
        "expires_at": timeutil.iso_ts(r.get("expires_at")),
        # 给人看/算天数的两个派生字段。缺了它们，管理页详情里
        # 「剩余 ? 天」会直接显示问号，过期时间也会露出原始 ISO 串。
        "expires_at_text": timeutil.fmt_ts(r.get("expires_at")),
        "days_left": timeutil.days_left(r.get("expires_at")),
        "created_at": timeutil.fmt_ts(r.get("created_at")),
        "last_access": timeutil.fmt_ts(r.get("last_access")),
        "permanent": r.get("expires_at") is None,
        "has_password": bool(r.get("password_hash")),
        "max_downloads": r.get("max_downloads") or 0,
        "downloads": r.get("downloads") or 0,
        "views": r.get("views") or 0,
        "note": r.get("note") or "",
        "created_by": r.get("created_by") or "",
        "expired": is_expired(r),
    }
    if with_title:
        # 分享人（列表 JOIN users 带出来的；没有 JOIN 时为空）
        d["created_by_name"] = (r.get("creator_nick") or r.get("creator_username") or "")
        if d["scope"] == "family":
            d["title"] = f"专题：{d['family']}"
            # 绑了 id 就按 id 数（改名不断链），老数据退回按名字
            if d["family_id"]:
                cnt = db.q1(f"SELECT COUNT(*) c FROM docs WHERE family_id=? AND {db.ALIVE}",
                            (d["family_id"],))
            else:
                cnt = db.q1(f"SELECT COUNT(*) c FROM docs WHERE family=? AND {db.ALIVE}",
                            (d["family"],))
            d["doc_count"] = int(cnt["c"]) if cnt else 0
        else:
            d["title"] = r.get("title") or "（已删除）"
            d["doc_count"] = 1
    return d


def members_of(row: dict) -> list[dict]:
    """这个分享能看到的文档列表。

    单文档分享 → 只有它自己；专题分享 → 该专题下全部文档（按时间序）。
    这样阅读页可以复用同一套「上下篇」逻辑。
    """
    if (row.get("scope") or "doc") == "family":
        fid = (row.get("family_id") or "").strip()
        if fid:
            rows = db.q(f"SELECT * FROM docs WHERE family_id=? AND {db.ALIVE} "
                        "ORDER BY created_at, title", (fid,))
            return [db.row_to_doc(dict(x)) for x in rows]
        fam = row.get("family") or ""
        if not fam:
            return []
        rows = db.q(f"SELECT * FROM docs WHERE family=? AND {db.ALIVE} "
                    "ORDER BY created_at, title", (fam,))
        return [db.row_to_doc(dict(x)) for x in rows]
    d = db.doc_by_id(row["doc_id"])
    return [db.row_to_doc(d)] if d else []


def record_visit(row: dict, *, ip: str = "", ua: str = "", action: str = "view") -> None:
    """记一次访问：谁（ip/ua/时间）在什么时候打开了这个分享。"""
    try:
        db.ex("INSERT INTO share_visits(id,share_id,token,ip,ip_region,ua,action,created_at)"
              " VALUES(?,?,?,?,?,?,?,now())",
              (db.new_id(), row["id"], row.get("token") or "",
               (ip or "")[:64], geoip.label(ip)[:64],
               (ua or "")[:200], action[:24]))
        if action == "view":
            db.ex("UPDATE shares SET views=COALESCE(views,0)+1, last_access=now() WHERE id=?",
                  (row["id"],))
        else:
            db.ex("UPDATE shares SET last_access=now() WHERE id=?", (row["id"],))
    except Exception:
        pass


def visits(share_id: str, limit: int = 100) -> list[dict]:
    rows = db.q("SELECT * FROM share_visits WHERE share_id=? ORDER BY created_at DESC LIMIT ?",
                (share_id, limit))
    out = []
    for r in rows:
        d = dict(r)
        d["created_at"] = timeutil.fmt_ts(d.get("created_at"))
        out.append(d)
    return out


def get_by_token(token: str) -> dict | None:
    return db.q1("SELECT * FROM shares WHERE token=?", (token,))


def list_for_doc(doc_id: str) -> list[dict]:
    rows = db.q("SELECT * FROM shares WHERE doc_id=? ORDER BY created_at DESC", (doc_id,))
    return [_row_out(dict(r)) for r in rows]


def list_all(limit: int = 200, *, created_by: str = "") -> list[dict]:
    """列分享。created_by 非空时只看该用户创建的（管理员可看全部）。"""
    # JOIN users 带上「谁分享的」—— 管理页要能看出每个链接是谁发出去的。
    sel = ("SELECT s.*, d.title, u.username AS creator_username, "
           "u.nickname AS creator_nick FROM shares s "
           "LEFT JOIN docs d ON d.id=s.doc_id "
           "LEFT JOIN users u ON u.id=s.created_by ")
    if created_by:
        rows = db.q(sel + "WHERE s.created_by=? ORDER BY s.created_at DESC LIMIT ?",
                    (created_by, limit))
    else:
        rows = db.q(sel + "ORDER BY s.created_at DESC LIMIT ?", (limit,))
    return [_row_out(dict(r), with_title=True) for r in rows]


def is_expired(row: dict) -> bool:
    exp = row.get("expires_at")
    if not exp:
        return False
    return timeutil.is_past(exp)


def revoke(sid: str) -> bool:
    if not db.q1("SELECT 1 FROM shares WHERE id=?", (sid,)):
        return False
    db.ex("DELETE FROM shares WHERE id=?", (sid,))
    return True


# ---------------- 访问凭证（密码通过的证明） ----------------
#
# 为什么需要：分享页输完密码后要跳去 /s/{token}/view 阅读，
# 而那个页面是 GET 导航，带不了自定义头，也没法把密码塞进 URL
# （会留在历史记录和 Referer 里）。所以要种一个签名 Cookie 当凭证。
#
# 之前根本没有这套东西，导致两个后果：
#   1. 输入正确密码后点「在线浏览」→ view 看到有密码 → 302 回落地页
#      → 前端又跳 view → 无限循环，用户看到的就是「无法预览」
#   2. 更严重：/api/doc/{id}/page/1?share={token} 只校验 token 存在、
#      不校验密码 → 知道 token 的人可以完全绕过密码读全文
COOKIE_PREFIX = "ad_sh_"
ACCESS_TTL = 12 * 3600          # 凭证最长 12 小时（分享本身可能更短，取小）


def _sign(payload: str) -> str:
    from . import auth
    return hmac.new(auth.secret().encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]


def cookie_name(token: str) -> str:
    return COOKIE_PREFIX + (token or "")


def make_access(token: str, expires_at=None) -> str:
    """生成访问凭证值：{exp}.{sig}，签名绑死 token。"""
    import time as _t
    exp = int(_t.time()) + ACCESS_TTL
    # 分享自己快过期时，凭证也不该活得更久
    if expires_at is not None:
        try:
            e = expires_at
            if isinstance(e, str):
                e = datetime.fromisoformat(e.replace("Z", "+00:00"))
            if e is not None:
                if e.tzinfo is None:
                    e = e.replace(tzinfo=timezone.utc)
                left = int((e - datetime.now(timezone.utc)).total_seconds())
                if left > 0:
                    exp = min(exp, int(_t.time()) + left)
                else:
                    return ""
        except Exception:
            pass
    payload = f"{token}|{exp}"
    return f"{exp}.{_sign(payload)}"


def check_access_value(token: str, value: str) -> bool:
    """校验凭证值是否有效（签名对、未过期、绑的是这个 token）。"""
    import time as _t
    try:
        exp_s, sig = (value or "").split(".", 1)
        exp = int(exp_s)
    except Exception:
        return False
    if exp < int(_t.time()):
        return False
    return hmac.compare_digest(sig, _sign(f"{token}|{exp}"))


def check_access(token: str, password: str = "") -> tuple[dict | None, str]:
    """校验访问权限。返回 (share_row, 错误信息)。"""
    row = get_by_token(token)
    if not row:
        return None, "链接不存在或已失效"
    if int(row.get("revoked") or 0) == 1:
        return None, "链接已失效"
    if is_expired(row):
        return None, "链接已过期"
    # 不在这里判下载次数：这里只管「能不能拿到访问凭证」。
    # 次数只约束下载（见 main._share_live(downloads=True)），
    # 否则次数用完后连「在线浏览」都进不去了。
    if row["password_hash"] and not _verify_password(password, row["password_hash"]):
        return None, "密码错误"
    return row, ""


def tally(token: str) -> None:
    """记录一次下载。"""
    db.ex("UPDATE shares SET downloads=downloads+1, last_access=now() WHERE token=?", (token,))


def allows_doc(row: dict, doc_id: str) -> bool:
    """这个分享是否能看到/下载指定的那一份文档。

    单文档分享：只认它自己。
    专题分享：认这个专题下所有存活文档 —— 分享的是「压缩包」，
    包里的每一份都能单独打开，但不能借这个链接读包外的东西。
    """
    doc_id = (doc_id or "").strip()
    if not doc_id:
        return False
    if (row.get("scope") or "doc") != "family":
        return doc_id == row.get("doc_id")
    fid = (row.get("family_id") or "").strip()
    if fid:
        r = db.q1(f"SELECT 1 x FROM docs WHERE id=? AND family_id=? AND {db.ALIVE}",
                  (doc_id, fid))
    else:
        fam = row.get("family") or ""
        if not fam:
            return False
        r = db.q1(f"SELECT 1 x FROM docs WHERE id=? AND family=? AND {db.ALIVE}",
                  (doc_id, fam))
    return bool(r)


def _doc_for(row: dict, doc_id: str = "") -> dict:
    """取分享范围内的一份文档；不在范围内直接报错。"""
    did = (doc_id or "").strip() or (row.get("doc_id") or "")
    if not allows_doc(row, did):
        raise ValueError("文档不在这个分享里")
    doc = db.doc_by_id(did)
    if not doc:
        raise ValueError("文档已删除")
    return doc


def file_name(doc: dict) -> str:
    """下载文件名带扩展名（早期只给 title，存下来双击打不开）。"""
    return db._with_ext(doc.get("title") or "document", doc.get("ext") or "")


def download_url(row: dict, doc_id: str = "") -> str:
    """生成对象存储预签名直链。doc_id 为空时用分享的代表文档。"""
    doc = _doc_for(row, doc_id)
    return store.presign_get(service.object_key(doc["stored"]), expires=900,
                             filename=file_name(doc), inline=False)


def preview_url(row: dict, doc_id: str = "") -> str:
    doc = _doc_for(row, doc_id)
    return store.presign_get(service.object_key(doc["stored"]), expires=900,
                             filename=file_name(doc),
                             content_type=doc.get("mime") or "application/octet-stream",
                             inline=True)


def verify_gate(row: dict, *, cookie: str = "", password: str = "") -> bool:
    """打开这份分享的凭证校验：密码 Cookie 或明文密码，二者有其一即可。

    落地页输完密码后会种 Cookie；专题分享里逐份下载/打包下载都是
    普通导航（带不了自定义头），只能靠这个 Cookie 或 URL 上的 password。
    无密码的分享直接放行。
    """
    if not row.get("password_hash"):
        return True
    tok = row.get("token") or ""
    if cookie and check_access_value(tok, cookie):
        return True
    if password and _verify_password(password, row["password_hash"]):
        return True
    return False
