"""用户、角色与权限。

设计取舍
--------
角色（role）只决定**默认权限**，具体权限用 perms 覆盖：

  · perms 为空  → 跟随角色预设（改角色即改权限，省事）
  · perms 非空  → 以这份清单为准（做「这个用户额外能上传」这类精细控制）

为什么不把权限直接塞进角色表里建第二张表：权限项是代码里固定的一组
能力（查看/下载/上传/分享/删除/管理），不是用户可扩展的数据。多一张表
只会多一次 join 和一次缓存失效点，收益为零。角色预设写在代码里，改角色
语义时改常量即可。

权限项（capability）
--------------------
  view      查看文档、检索、阅读、收藏
  download  下载原文件
  upload    上传入库、改元数据、重新解析
  share     创建/撤销分享链接
  delete    删除文档
  manage    用户与角色管理（只有管理员该有）

默认角色
--------
  admin   全部权限（含 manage）
  user    查看 + 下载 + 上传 + 分享（新注册用户的默认值）
  viewer  查看 + 下载（只读）

删除用户时的取舍：不删其上传的文档，只把 owner_id 置空（变成公共文档）。
文档是资产，删人连带删资料属于不可逆的破坏。
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

from . import auth, db, i18n, timeutil

# 权限项：顺序即前端展示顺序
ALL_PERMS: tuple[str, ...] = ("view", "download", "upload", "share", "delete", "manage")

PERM_LABEL: dict[str, str] = {
    "view": "查看",
    "download": "下载",
    "upload": "上传",
    "share": "分享",
    "delete": "删除",
    "manage": "用户管理",
}

PERM_DESC: dict[str, str] = {
    "view": "浏览书架、检索全文、进入阅读器",
    "download": "下载文档原文件",
    "upload": "上传文档、修改元数据、重新解析",
    "share": "创建对外分享链接（可设密码与有效期）",
    "delete": "删除文档（不可恢复，请谨慎授予）",
    "manage": "管理用户、角色与权限",
}

# 角色预设
ROLE_PRESETS: dict[str, list[str]] = {
    "admin": ["view", "download", "upload", "share", "delete", "manage"],
    "user": ["view", "download", "upload", "share"],
    "viewer": ["view", "download"],
}

ROLE_LABEL: dict[str, str] = {
    "admin": "管理员",
    "user": "普通用户",
    "viewer": "只读用户",
}

DEFAULT_ROLE = "user"

# 账号允许两种形态：手机号（11 位数字）或邮箱。
# 之所以不再允许「随便起个英文名」：邮箱/手机号是天然的弱唯一标识，
# 后面要接「找回密码」「绑定通知」都用得上，一开始就收对能省一次迁移。
PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
USERNAME_RE = re.compile(r"^(?:1[3-9]\d{9}|[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})$")
MIN_PASSWORD = 6


class UserError(ValueError):
    """用户操作的业务错误（消息直接回给前端）。"""


class ValidationError(UserError):
    """输入格式不对（账号格式、密码太短）。

    和 UserError 分开是因为：格式错误是用户**当场就能改对**的，
    不该算作一次「攻击尝试」去消耗限速额度 ——
    否则有人连打 6 次短密码，就被锁 5 分钟，非常挫。
    上限、重名这类才计入限速。
    """


# ---------------- 查询 ----------------

def _norm_perms(raw: Any) -> list[str]:
    """把库里的 perms 字段规整成权限清单（空 = 跟随角色）。"""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        items = raw
    else:
        s = str(raw).strip()
        if not s:
            return []
        try:
            items = json.loads(s)
        except Exception:
            items = [x.strip() for x in s.split(",")]
    return [p for p in dict.fromkeys(str(i).strip() for i in items) if p in ALL_PERMS]


def effective_perms(row: dict | None) -> list[str]:
    """算出一个用户实际拥有的权限。"""
    if not row:
        return []
    if not row.get("enabled", 1):
        return []
    role = (row.get("role") or DEFAULT_ROLE).strip()
    own = _norm_perms(row.get("perms"))
    if own:
        return own
    return list(ROLE_PRESETS.get(role, ROLE_PRESETS[DEFAULT_ROLE]))


def public_view(row: dict) -> dict:
    """给前端的用户信息（绝不包含口令哈希）。"""
    perms = effective_perms(row)
    nick = (row.get("nickname") or "").strip()
    return {
        "id": row.get("id"),
        "username": row.get("username"),
        # 昵称是可选的显示名；没填就回落到用户名，前端不用到处判空
        "nickname": nick,
        "display": nick or row.get("username"),
        "role": row.get("role") or DEFAULT_ROLE,
        "role_label": i18n.tr(ROLE_LABEL.get(row.get("role") or DEFAULT_ROLE, "普通用户")),
        "perms": perms,
        "own_perms": _norm_perms(row.get("perms")),
        "enabled": bool(row.get("enabled", 1)),
        "note": row.get("note") or "",
        "created_at": timeutil.naive_from_app_tz(row.get("created_at") or ""),
        "last_login": timeutil.naive_from_app_tz(row.get("last_login") or ""),
        # 界面偏好：空 = 跟随浏览器
        "lang": row.get("lang") or "",
        "tz": row.get("tz") or "",
    }


def by_username(username: str) -> dict | None:
    u = (username or "").strip()
    if not u:
        return None
    r = db.q1("SELECT * FROM users WHERE lower(username)=lower(?)", (u,))
    return dict(r) if r else None


def by_id(user_id: str) -> dict | None:
    if not user_id:
        return None
    r = db.q1("SELECT * FROM users WHERE id=?", (user_id,))
    return dict(r) if r else None


def list_users() -> list[dict]:
    rows = db.q("SELECT * FROM users ORDER BY "
                "CASE role WHEN 'admin' THEN 0 WHEN 'user' THEN 1 ELSE 2 END, created_at")
    return [public_view(dict(r)) for r in rows]


def search(*, q: str = "", role: str = "", status: str = "",
           limit: int = 500, offset: int = 0) -> dict:
    """管理页的用户列表（支持搜索 / 按角色 / 按状态 / 分页）。

    为什么不在前端筛：用户会涨（公司里几十上百个不算多），
    但「有几十个用户后一页塞不下」是必现的，分页放后端才不用改两次。
    排序保持原样：管理员 → 普通用户 → 其它，组内按创建时间。
    """
    where, args = [], []
    if q:
        where.append("(username ILIKE %s OR COALESCE(nickname,'') ILIKE %s)")
        like = f"%{q}%"
        args.extend([like, like])
    if role:
        where.append("role=%s")
        args.append(role)
    if status == "enabled":
        where.append("COALESCE(enabled,1)=1")
    elif status == "disabled":
        where.append("COALESCE(enabled,1)=0")
    cond = (" WHERE " + " AND ".join(where)) if where else ""
    total = db.q1("SELECT COUNT(*) c FROM users" + cond, args) or {"c": 0}
    rows = db.q(
        "SELECT * FROM users" + cond + " ORDER BY "
        "CASE role WHEN 'admin' THEN 0 WHEN 'user' THEN 1 ELSE 2 END, created_at "
        "LIMIT %s OFFSET %s", args + [limit, offset])
    return {"items": [public_view(dict(r)) for r in rows],
            "total": int(total["c"])}


def count() -> int:
    r = db.q1("SELECT COUNT(*) c FROM users")
    return int(r["c"]) if r else 0


def admin_count() -> int:
    r = db.q1("SELECT COUNT(*) c FROM users WHERE role='admin' AND enabled=1")
    return int(r["c"]) if r else 0


def has_perm(row: dict | None, perm: str) -> bool:
    return perm in effective_perms(row)


# ---------------- 写入 ----------------

def create(username: str, password: str, *, role: str = DEFAULT_ROLE,
           perms: list[str] | None = None, note: str = "",
           nickname: str = "") -> dict:
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        raise ValidationError("账号请填手机号或邮箱")
    if len(password or "") < MIN_PASSWORD:
        raise ValidationError(f"密码至少 {MIN_PASSWORD} 位")
    if role not in ROLE_PRESETS:
        raise UserError("角色不存在")
    if by_username(username):
        raise UserError("该账号已被注册")

    uid = db.new_id()
    db.ex(
        "INSERT INTO users(id,username,nickname,password_hash,role,perms,enabled,note,created_at) "
        "VALUES(?,?,?,?,?,?,1,?,?)",
        (uid, username, (nickname or "").strip()[:40], auth.hash_password(password), role,
         json.dumps(_norm_perms(perms), ensure_ascii=False) if perms else "",
         (note or "")[:200], db.now()),
    )
    return public_view(by_id(uid) or {})


def update(user_id: str, payload: dict) -> dict:
    row = by_id(user_id)
    if not row:
        raise UserError("用户不存在")

    sets: list[str] = []
    args: list[Any] = []

    if "role" in payload:
        role = str(payload.get("role") or "").strip()
        if role not in ROLE_PRESETS:
            raise UserError("角色不存在")
        # 不能把最后一个管理员降级，否则没人能再进管理页
        if row.get("role") == "admin" and role != "admin" and admin_count() <= 1:
            raise UserError("这是最后一个管理员，不能降级")
        sets.append("role=?")
        args.append(role)

    if "perms" in payload:
        perms = payload.get("perms")
        # 传 null / 空数组 = 恢复成跟随角色
        if perms in (None, "", []):
            sets.append("perms=?")
            args.append("")
        else:
            unknown = [p for p in perms if p not in ALL_PERMS]
            if unknown:
                raise UserError("未知权限：" + "、".join(map(str, unknown)))
            sets.append("perms=?")
            args.append(json.dumps(_norm_perms(perms), ensure_ascii=False))

    if "enabled" in payload:
        enabled = 1 if payload.get("enabled") else 0
        if not enabled:
            if row.get("role") == "admin" and admin_count() <= 1:
                raise UserError("这是最后一个管理员，不能停用")
            if row.get("id") == (payload.get("_self_id") or ""):
                raise UserError("不能停用自己")
        sets.append("enabled=?")
        args.append(enabled)

    if "nickname" in payload:
        sets.append("nickname=?")
        args.append(str(payload.get("nickname") or "").strip()[:40])

    if "note" in payload:
        sets.append("note=?")
        args.append(str(payload.get("note") or "")[:200])

    # 界面偏好：语言与时区。空串 = 跟随请求（浏览器 Accept-Language / 时区）
    if "lang" in payload:
        from . import i18n as _i18n
        raw = str(payload.get("lang") or "").strip()
        if raw:
            code = _i18n.normalize_lang(raw)
            if not code:
                raise UserError("不支持的语言")
            sets.append("lang=?")
            args.append(code)
        else:
            sets.append("lang=?")
            args.append("")

    if "tz" in payload:
        from . import timeutil as _tu
        raw = str(payload.get("tz") or "").strip()
        if raw and not _tu.valid_tz(raw):
            raise UserError("不支持的时区")
        sets.append("tz=?")
        args.append(raw)

    if payload.get("password"):
        pw = str(payload["password"])
        if len(pw) < MIN_PASSWORD:
            raise ValidationError(f"密码至少 {MIN_PASSWORD} 位")
        sets.append("password_hash=?")
        args.append(auth.hash_password(pw))

    if sets:
        args.append(user_id)
        db.ex(f"UPDATE users SET {', '.join(sets)} WHERE id=?", args)
    return public_view(by_id(user_id) or {})


def delete(user_id: str, *, self_id: str = "") -> bool:
    row = by_id(user_id)
    if not row:
        raise UserError("用户不存在")
    if user_id == self_id:
        raise UserError("不能删除自己")
    if row.get("role") == "admin" and admin_count() <= 1:
        raise UserError("这是最后一个管理员，不能删除")
    # 文档是资产：只解除归属，不连带删除
    db.ex("UPDATE docs SET owner_id='' WHERE owner_id=?", (user_id,))
    db.ex("DELETE FROM users WHERE id=?", (user_id,))
    return True


def touch_login(user_id: str) -> None:
    db.ex("UPDATE users SET last_login=? WHERE id=?", (db.now(), user_id))


# ---------------- 首次启动引导 ----------------

def ensure_bootstrap_admin() -> None:
    """库里一个用户都没有时，用 .env 的口令建出第一个管理员。

    这样从「单口令」升级上来的老部署不用手工建账号：原来的口令继续能登录，
    只是用户名固定为 admin，登录后可以在管理页改掉或新建用户。
    """
    try:
        if count() > 0:
            return
    except Exception:
        return

    pw_hash = (auth.legacy_password_hash() or "").strip()
    username = (os.environ.get("ADMIN_USERNAME") or "admin").strip() or "admin"
    if pw_hash:
        uid = db.new_id()
        db.ex(
            "INSERT INTO users(id,username,password_hash,role,perms,enabled,note,created_at) "
            "VALUES(?,?,?,'admin','',1,?,?)",
            (uid, username, pw_hash, "由 ADMIN_PASSWORD_HASH 初始化", db.now()),
        )
        print(f"[users] 已用环境变量口令创建管理员：{username}", flush=True)
    else:
        print("[users] 尚无任何用户，且未设置 ADMIN_PASSWORD_HASH；"
              "请设置后重启，或通过注册接口创建首个账号。", flush=True)


def meta() -> dict:
    """给前端渲染权限勾选框用的元数据。"""
    return {
        "all_perms": list(ALL_PERMS),
        "perm_labels": i18n.tr_all(PERM_LABEL),
        "perm_desc": i18n.tr_all(PERM_DESC),
        "roles": [{"key": k, "label": i18n.tr(ROLE_LABEL[k]), "perms": list(v)}
                  for k, v in ROLE_PRESETS.items()],
        "default_role": DEFAULT_ROLE,
        "min_password": MIN_PASSWORD,
    }