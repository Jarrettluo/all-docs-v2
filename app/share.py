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

from . import db, service, store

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
           scope: str = "doc", family: str = "") -> dict:
    """创建分享。

    days=0 表示永久有效；max_downloads=0 表示不限次数。

    scope="doc"    分享单份文档（原有行为，doc_id 必填）
    scope="family" 分享整个专题 —— 一个系列的文档都能被看到。
                   这时 doc_id 存系列里第一份（用于落地页展示），
                   family 存专题名，访问时按 family 展开全部成员。
    """
    scope = (scope or "doc").strip()
    if scope not in ("doc", "family"):
        raise ValueError("分享范围只能是 doc 或 family")

    if scope == "family":
        family = (family or "").strip()
        if not family:
            raise ValueError("专题分享需要指定专题名")
        members = db.q("SELECT id FROM docs WHERE family=? ORDER BY created_at", (family,))
        if not members:
            raise ValueError("该专题下没有文档")
        doc_id = members[0]["id"]     # 落地页用第一份做代表
    else:
        if not db.doc_by_id(doc_id):
            raise ValueError("文档不存在")

    sid = db.new_id()
    token = _new_token()
    expires = None
    if days and days > 0:
        expires = datetime.now(timezone.utc) + timedelta(days=days)
    db.ex(
        "INSERT INTO shares(id,token,doc_id,password_hash,expires_at,max_downloads,"
        "downloads,note,created_by,scope,family,views,created_at) "
        "VALUES(?,?,?,?,?,?,0,?,?,?,?,0,now())",
        (sid, token, doc_id, _hash_password(password), expires, max_downloads, note,
         created_by, scope, family),
    )
    return {"id": sid, "token": token, "expires_at": expires.isoformat() if expires else None,
            "has_password": bool(password), "max_downloads": max_downloads,
            "scope": scope, "family": family}


def _row_out(r: dict, *, with_title: bool = False) -> dict:
    """把库里的 share 行转成前端结构。"""
    d = {
        "id": r["id"], "token": r["token"], "doc_id": r["doc_id"],
        "scope": r.get("scope") or "doc",
        "family": r.get("family") or "",
        "expires_at": r["expires_at"].isoformat() if r.get("expires_at") else None,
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
        if d["scope"] == "family":
            d["title"] = f"专题：{d['family']}"
            cnt = db.q1("SELECT COUNT(*) c FROM docs WHERE family=?", (d["family"],))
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
        fam = row.get("family") or ""
        if not fam:
            return []
        rows = db.q("SELECT * FROM docs WHERE family=? ORDER BY created_at, title", (fam,))
        return [db.row_to_doc(dict(x)) for x in rows]
    d = db.doc_by_id(row["doc_id"])
    return [db.row_to_doc(d)] if d else []


def record_visit(row: dict, *, ip: str = "", ua: str = "", action: str = "view") -> None:
    """记一次访问：谁（ip/ua/时间）在什么时候打开了这个分享。"""
    try:
        db.ex("INSERT INTO share_visits(id,share_id,token,ip,ua,action,created_at)"
              " VALUES(?,?,?,?,?,?,now())",
              (db.new_id(), row["id"], row.get("token") or "",
               (ip or "")[:64], (ua or "")[:200], action[:24]))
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
        ca = d.get("created_at")
        if ca is not None and not isinstance(ca, str):
            try:
                d["created_at"] = ca.strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                d["created_at"] = str(ca)
        out.append(d)
    return out


def get_by_token(token: str) -> dict | None:
    return db.q1("SELECT * FROM shares WHERE token=?", (token,))


def list_for_doc(doc_id: str) -> list[dict]:
    rows = db.q("SELECT * FROM shares WHERE doc_id=? ORDER BY created_at DESC", (doc_id,))
    return [_row_out(dict(r)) for r in rows]


def list_all(limit: int = 200, *, created_by: str = "") -> list[dict]:
    """列分享。created_by 非空时只看该用户创建的（管理员可看全部）。"""
    if created_by:
        rows = db.q("SELECT s.*, d.title FROM shares s LEFT JOIN docs d ON d.id=s.doc_id "
                    "WHERE s.created_by=? ORDER BY s.created_at DESC LIMIT ?",
                    (created_by, limit))
    else:
        rows = db.q("SELECT s.*, d.title FROM shares s LEFT JOIN docs d ON d.id=s.doc_id "
                    "ORDER BY s.created_at DESC LIMIT ?", (limit,))
    return [_row_out(dict(r), with_title=True) for r in rows]


def is_expired(row: dict) -> bool:
    exp = row.get("expires_at")
    if not exp:
        return False
    if isinstance(exp, str):
        try:
            exp = datetime.fromisoformat(exp.replace("Z", "+00:00"))
        except ValueError:
            return False
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) > exp


def revoke(sid: str) -> bool:
    if not db.q1("SELECT 1 FROM shares WHERE id=?", (sid,)):
        return False
    db.ex("DELETE FROM shares WHERE id=?", (sid,))
    return True


def check_access(token: str, password: str = "") -> tuple[dict | None, str]:
    """校验访问权限。返回 (share_row, 错误信息)。"""
    row = get_by_token(token)
    if not row:
        return None, "链接不存在或已失效"
    if is_expired(row):
        return None, "链接已过期"
    if row["max_downloads"] and row["downloads"] >= row["max_downloads"]:
        return None, "下载次数已用完"
    if row["password_hash"] and not _verify_password(password, row["password_hash"]):
        return None, "密码错误"
    return row, ""


def tally(token: str) -> None:
    """记录一次下载。"""
    db.ex("UPDATE shares SET downloads=downloads+1, last_access=now() WHERE token=?", (token,))


def download_url(row: dict) -> str:
    """生成对象存储预签名直链。"""
    doc = db.doc_by_id(row["doc_id"])
    if not doc:
        raise ValueError("文档已删除")
    return store.presign_get(service.object_key(doc["stored"]), expires=900,
                             filename=doc["title"], inline=False)


def preview_url(row: dict) -> str:
    doc = db.doc_by_id(row["doc_id"])
    if not doc:
        raise ValueError("文档已删除")
    return store.presign_get(service.object_key(doc["stored"]), expires=900,
                             filename=doc["title"],
                             content_type=doc.get("mime") or "application/octet-stream",
                             inline=True)