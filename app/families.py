"""专题（family）：实体化的归档容器。

为什么从字符串升级成表
----------------------
原来 docs.family 只是一个 TEXT。三个后果：
  · 改名要 UPDATE 几百行，还会打断已发出的分享（shares.family 存的是名字快照）
  · 没地方放简介、讲师、封面、可见性
  · 「专题」只有名字，没法有生命周期（归档、排序、归属人）

现在 families 是实体，docs.family_id 指向它。
docs.family 保留为**显示名快照**，由 bind()/rename() 同步维护 ——
所有既有按字符串分组的 SQL 一行都不用改，回滚也容易。

基数：一份文档最多属于一个专题（一对多）
----------------------------------------
多对多的需求由「合集」(collection_docs) 与「标签」(docs.tags) 承担。
专题是归档语义（这门课的讲义收在这个柜子里），
不是引用语义（同一篇论文被多个项目引用），所以必须唯一。

权限
----
  管理员：建 / 改名 / 改元信息 / 归档 / 删除 / 调整顺序
  普通用户：查看、往已有专题上传、打标签
普通用户**不能新建专题**——这是垃圾专题（GB/T35273、测试…）的根源。
"""
from __future__ import annotations

from . import db, i18n, timeutil

# 专题类型。只保留有明确语义的几种，避免变成又一个自由标签。
KINDS: dict[str, str] = {
    "course": "课程",
    "seminar": "研讨",
    "series": "系列",
    "project": "项目",
    "misc": "其他",
}

VISIBILITY: dict[str, str] = {
    "internal": "内部可见",
    "admin_only": "仅管理员",
}

MAX_NAME = 60


class FamilyError(Exception):
    pass


def _norm_kind(k: str) -> str:
    return k if k in KINDS else "misc"


def _norm_vis(v: str) -> str:
    return v if v in VISIBILITY else "internal"


def _clean_name(name: str) -> str:
    n = (name or "").strip()
    n = " ".join(n.split())
    if not n:
        raise FamilyError("专题名不能为空")
    if len(n) > MAX_NAME:
        raise FamilyError(f"专题名不超过 {MAX_NAME} 字")
    return n


def row_out(r: dict) -> dict:
    """库行 → 前端结构。"""
    return {
        "id": r["id"],
        "name": r["name"],
        "kind": r.get("kind") or "misc",
        "kind_label": i18n.tr(KINDS.get(r.get("kind") or "misc", "其他")),
        "description": r.get("description") or "",
        "lecturer": r.get("lecturer") or "",
        "cover": r.get("cover") or "",
        "owner_id": r.get("owner_id") or "",
        "visibility": r.get("visibility") or "internal",
        "allow_member_share": int(r.get("allow_member_share") or 0) == 1,
        "status": r.get("status") or "active",
        "sort_mode": r.get("sort_mode") or "created",
        "auto": int(r.get("auto") or 0) == 1,
        "count": int(r.get("count") or 0),
        "latest": timeutil.naive_from_app_tz(r.get("latest") or ""),
        "bytes": int(r.get("bytes") or 0),
        "created_at": timeutil.naive_from_app_tz(r.get("created_at") or ""),
        "updated_at": timeutil.naive_from_app_tz(r.get("updated_at") or ""),
    }


# ---------------- 查询 ----------------

_SELECT = """
SELECT f.*,
       COALESCE(c.n, 0) AS count,
       c.latest AS latest,
       COALESCE(c.bytes, 0) AS bytes
  FROM families f
  LEFT JOIN (
        SELECT family_id, COUNT(*) n, MAX(created_at) latest, SUM(size) bytes
          FROM docs
         WHERE COALESCE(family_id,'') <> '' AND {alive}
         GROUP BY family_id
  ) c ON c.family_id = f.id
"""


def list_all(*, include_archived: bool = False, kind: str = "",
             admin: bool = False, q: str = "") -> list[dict]:
    """专题清单。按「份数多的在前」排，让主力专题自然浮上来。

    admin=False 时会滤掉 admin_only 的专题 —— 普通用户看不到。
    """
    where, args = ["1=1"], []
    if not include_archived:
        where.append("COALESCE(f.status,'active')='active'")
    if kind:
        where.append("f.kind=%s")
        args.append(_norm_kind(kind))
    if not admin:
        where.append("COALESCE(f.visibility,'internal')<>'admin_only'")
    if q:
        where.append("(f.name ILIKE %s OR f.description ILIKE %s)")
        args += [f"%{q}%", f"%{q}%"]
    sql = (_SELECT.format(alive=db.ALIVE) + " WHERE " + " AND ".join(where) +
           " ORDER BY count DESC, COALESCE(c.latest,'') DESC, f.name")
    return [row_out(r) for r in db.q(sql, args)]


def get(fid: str) -> dict | None:
    r = db.q1(_SELECT.format(alive=db.ALIVE) + " WHERE f.id=%s", (fid,))
    return row_out(r) if r else None


def raw(fid: str) -> dict | None:
    return db.q1("SELECT * FROM families WHERE id=%s", (fid,))


def by_name(name: str) -> dict | None:
    return db.q1("SELECT * FROM families WHERE name=%s", ((name or "").strip(),))


def can_see(fam: dict | None, *, admin: bool) -> bool:
    """普通用户看不到 admin_only 的专题。"""
    if not fam:
        return False
    if admin:
        return True
    return (fam.get("visibility") or "internal") != "admin_only"


# ---------------- 写入 ----------------

def create(name: str, *, kind: str = "misc", description: str = "",
           lecturer: str = "", owner_id: str = "", visibility: str = "internal",
           allow_member_share: bool = True, auto: bool = False) -> dict:
    name = _clean_name(name)
    if by_name(name):
        raise FamilyError("已存在同名专题")
    fid = db.new_id()
    db.ex(
        "INSERT INTO families(id,name,kind,description,lecturer,owner_id,visibility,"
        "allow_member_share,status,sort_mode,auto,sort,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (fid, name, _norm_kind(kind), (description or "").strip()[:600],
         (lecturer or "").strip()[:80], owner_id or "", _norm_vis(visibility),
         1 if allow_member_share else 0, "active", "created",
         1 if auto else 0, 0, db.now(), db.now()),
    )
    return get(fid) or {}


def update(fid: str, patch: dict) -> dict:
    row = raw(fid)
    if not row:
        raise FamilyError("专题不存在")
    fields, args = [], []

    if "name" in patch:
        name = _clean_name(patch["name"])
        if name != row["name"]:
            dup = by_name(name)
            if dup and dup["id"] != fid:
                raise FamilyError("已存在同名专题")
            fields.append("name=%s")
            args.append(name)
    for key, col, limit in (("description", "description", 600),
                            ("lecturer", "lecturer", 80),
                            ("cover", "cover", 200)):
        if key in patch:
            fields.append(f"{col}=%s")
            args.append(str(patch.get(key) or "").strip()[:limit])
    if "kind" in patch:
        fields.append("kind=%s")
        args.append(_norm_kind(patch["kind"]))
    if "visibility" in patch:
        fields.append("visibility=%s")
        args.append(_norm_vis(patch["visibility"]))
    if "allow_member_share" in patch:
        fields.append("allow_member_share=%s")
        args.append(1 if patch["allow_member_share"] else 0)
    if "status" in patch:
        st = patch["status"] if patch["status"] in ("active", "archived") else "active"
        fields.append("status=%s")
        args.append(st)
    # 手动改过名字/元信息后，就不再是「自动归组」的可疑专题了
    fields.append("auto=0")
    if not fields:
        return get(fid) or {}

    fields.append("updated_at=%s")
    args.append(db.now())
    args.append(fid)
    db.ex(f"UPDATE families SET {', '.join(fields)} WHERE id=%s", args)

    # 改名要同步 docs.family（显示名快照），否则按字符串分组的旧查询会看到两个名字
    if "name" in patch:
        new_name = _clean_name(patch["name"])
        db.ex("UPDATE docs SET family=%s WHERE family_id=%s", (new_name, fid))
        db.ex("UPDATE shares SET family=%s WHERE family_id=%s", (new_name, fid))
    return get(fid) or {}


def remove(fid: str, *, mode: str = "unbind") -> dict:
    """删除专题。

    mode='unbind'（默认）：文档不删，只解绑 → 回到「未归类」。
        这是安全的默认值：专题是容器，删容器不该连内容一起毁。
    mode='purge'：连文档一起进回收站（软删，30 天可恢复）。
        只有明确要求时才走这条。
    """
    row = raw(fid)
    if not row:
        raise FamilyError("专题不存在")
    n = db.q1(f"SELECT COUNT(*) c FROM docs WHERE family_id=%s AND {db.ALIVE}", (fid,))
    count = int(n["c"]) if n else 0
    doc_ids = [r["id"] for r in
               db.q(f"SELECT id FROM docs WHERE family_id=%s AND {db.ALIVE}", (fid,))]
    if mode == "purge":
        # 顺序不能颠倒：先把 id 拿出来，再软删，最后才清归属。
        # （先前写成了「先清归属再软删」→ 软删的 WHERE family_id=? 已经
        #  匹配不到任何行，等于这一批文档根本没进回收站。）
        if doc_ids:
            ph = ",".join(["?"] * len(doc_ids))
            db.ex(f"UPDATE docs SET deleted_at=? WHERE id IN ({ph})",
                  [db.now()] + doc_ids)
            # 文档级分享也要吊销：文档都进回收站了，外链还能打开就说不通
            # （delete_doc 对单份删除就是这么做的，这里漏了）
            db.ex(f"UPDATE shares SET revoked=1 WHERE COALESCE(revoked,0)=0 "
                  f"AND doc_id IN ({ph})", doc_ids)
        # 归属也要清掉，否则从回收站恢复出来的文档会指向一个已不存在的
        # 专题 —— 专题页 404、侧栏也看不到，文档等于蒸发了。
        db.ex("UPDATE docs SET family_id='', family='' WHERE family_id=%s", (fid,))
    else:
        db.ex("UPDATE docs SET family_id='', family='' WHERE family_id=%s", (fid,))
    # 分享绑的是 id，专题没了就吊销（否则点开是空专题）
    db.ex("UPDATE shares SET revoked=1 WHERE family_id=%s", (fid,))
    db.ex("DELETE FROM families WHERE id=%s", (fid,))
    return {"id": fid, "name": row["name"], "docs": count, "mode": mode}


# ---------------- 文档归属 ----------------

def bind(doc_id: str, fid: str) -> dict:
    """把文档挂到某个专题（fid 为空 = 取消归类）。"""
    doc = db.doc_by_id(doc_id)
    if not doc:
        raise FamilyError("文档不存在")
    if not fid:
        db.ex("UPDATE docs SET family_id='', family='' WHERE id=%s", (doc_id,))
        return {"doc_id": doc_id, "family_id": "", "family": ""}
    fam = raw(fid)
    if not fam:
        raise FamilyError("专题不存在")
    db.ex("UPDATE docs SET family_id=%s, family=%s WHERE id=%s",
          (fid, fam["name"], doc_id))
    db.ex("UPDATE families SET updated_at=%s WHERE id=%s", (db.now(), fid))
    return {"doc_id": doc_id, "family_id": fid, "family": fam["name"]}


def bind_by_name(doc_id: str, name: str) -> dict | None:
    """按名字挂专题，**只在专题已存在时**生效。

    这是自动归组的关键改动：以前 _guess_family() 猜出什么就新建什么专题，
    于是 GB/T35273、CN202310123456.7、测试 这些单篇伪专题不断冒出来。
    现在猜出来先去 families 里查 —— 有就挂上（日报类继续自动归档），
    没有就留在未归类，等管理员建专题。

    返回 None 表示「这个专题还不存在」，调用方应把文档留在未归类。
    """
    name = (name or "").strip()
    if not name:
        return None
    fam = by_name(name)
    if not fam:
        return None
    return bind(doc_id, fam["id"])


def docs(fid: str, *, limit: int = 60, offset: int = 0, sort: str = "created",
         month: str = "") -> dict:
    """专题内文档（分页）。"""
    where = ["family_id=%s", db.ALIVE]
    args: list = [fid]
    if month:
        where.append("substring(created_at,1,7)=%s")
        args.append(month)
    order = {
        "created": "created_at DESC",
        "old": "created_at ASC",
        "title": "title ASC",
        "size": "size DESC",
        "pages": "page_count DESC",
        "manual": "COALESCE(family_seq,0) ASC, created_at ASC",
    }.get(sort, "created_at DESC")
    cond = " AND ".join(where)
    total = db.q1(f"SELECT COUNT(*) c FROM docs WHERE {cond}", args)
    rows = db.q(f"SELECT * FROM docs WHERE {cond} ORDER BY {order} LIMIT %s OFFSET %s",
                args + [limit, offset])
    months = [{"key": r["m"], "count": r["c"]} for r in db.q(
        f"SELECT substring(created_at,1,7) m, COUNT(*) c FROM docs "
        f"WHERE family_id=%s AND {db.ALIVE} GROUP BY 1 ORDER BY 1 DESC LIMIT 36", (fid,))]
    return {
        "total": int(total["c"]) if total else 0,
        "docs": [db.row_to_doc(r) for r in rows],
        "months": months,
    }


def reorder(fid: str, doc_ids: list[str]) -> int:
    """手动排序：按传入顺序写 family_seq。"""
    n = 0
    for i, did in enumerate(doc_ids or []):
        db.ex("UPDATE docs SET family_seq=%s WHERE id=%s AND family_id=%s",
              (i + 1, did, fid))
        n += 1
    if n:
        db.ex("UPDATE families SET sort_mode='manual', updated_at=%s WHERE id=%s",
              (db.now(), fid))
    return n


def unfiled_count() -> int:
    r = db.q1(f"SELECT COUNT(*) c FROM docs WHERE COALESCE(family_id,'')='' AND {db.ALIVE}")
    return int(r["c"]) if r else 0


def summary(admin: bool = False) -> dict:
    """总览用：各类型份数 + 可疑的自动专题。

    admin 必须和列表用同一个口径：列表按 manage 身份多看见 admin_only 的专题，
    汇总却按普通用户口径算，就会出现「标题写 6 个专题、下面写 5 个专题」——
    同一屏两组数字打架。
    """
    rows = list_all(admin=admin)
    by_kind: dict[str, int] = {}
    for f in rows:
        by_kind[f["kind"]] = by_kind.get(f["kind"], 0) + 1
    return {
        "total": len(rows),
        "docs": sum(f["count"] for f in rows),
        "unfiled": unfiled_count(),
        "by_kind": [{"key": k, "label": i18n.tr(KINDS[k]), "count": v}
                    for k, v in by_kind.items()],
        # 单篇的自动专题 = 大概率是垃圾，管理员一眼能看到并处理
        "suspect": [f for f in rows if f["auto"] and f["count"] <= 1],
    }