"""用例集：全文检索。"""
from __future__ import annotations

import time

PW = "Test1234!"


def run(c: "Client", R: "Report", ctx: dict):
    adm = c.as_user("13800000001", PW)
    u = c.as_user("13800000002", PW)
    ids = ctx.get("ids") or {}

    # ══════════════════════════════════════════════════════
    R.section("F. 全文检索")

    # 造两份对照文档：一份含完整短语，一份词分散
    fam_search = adm.fam_id("检索自测")
    a = u.upload_id("检索短语命中.txt",
                    "本文讨论量子纠缠通信的实验进展与工程实现。".encode(),
                    family_id=fam_search)
    b = u.upload_id("检索词分散.txt",
                    "量子力学基础导论。通信原理与技术。两份内容互不相干。".encode(),
                    family_id=fam_search)
    time.sleep(4)

    if not (a and b):
        R.bad("检索测试文档上传", "上传失败")
        return ctx

    # 普通检索：两个词分开命中，两份都该出现
    r = u.get("/api/search?q=%E9%87%8F%E5%AD%90%20%E9%80%9A%E4%BF%A1&limit=50")
    docs = (r.data or {}).get("docs") or []
    got = {x["id"] for x in docs}
    R.check(a in got and b in got, "普通检索：词分散也能命中",
            f"命中 {len(got)} 份")

    # 短语检索：只命中连在一起出现的那份
    r = u.get("/api/search?q=%22%E9%87%8F%E5%AD%90%E7%BA%A0%E7%BC%A0%E9%80%9A%E4%BF%A1%22&limit=50")
    docs = (r.data or {}).get("docs") or []
    got = {x["id"] for x in docs}
    R.check(a in got and b not in got, "短语检索只命中完整短语",
            f"命中 {got}")

    # 排除词
    r = u.get("/api/search?q=%E9%87%8F%E5%AD%90%20-%E9%80%9A%E4%BF%A1&limit=50")
    docs = (r.data or {}).get("docs") or []
    got = {x["id"] for x in docs}
    R.check(a not in got and b not in got, "排除词生效（都含通信被排掉）",
            f"命中 {got}")

    # 摘要与高亮
    r = u.get("/api/search?q=%E9%87%8F%E5%AD%90&limit=5")
    docs = (r.data or {}).get("docs") or []
    with_snip = [d for d in docs if d.get("snippet")]
    R.check(bool(with_snip), "检索结果带摘要片段",
            f"{len(docs)} 份里 {len(with_snip)} 份有摘要")
    R.check(any("<mark>" in (d.get("snippet") or "") for d in with_snip),
            "摘要含 <mark> 高亮")

    # 翻页不重复
    r1 = u.get("/api/search?limit=2&offset=0&group=")
    r2 = u.get("/api/search?limit=2&offset=2&group=")
    d1 = {x["id"] for x in ((r1.data or {}).get("docs") or [])}
    d2 = {x["id"] for x in ((r2.data or {}).get("docs") or [])}
    R.check(not (d1 & d2), "翻页两页无重复", f"交集 {d1 & d2}")

    # total 与全量一致
    total = (r1.data or {}).get("total") or 0
    r = u.get("/api/search?limit=500&group=")
    real = len((r.data or {}).get("docs") or [])
    R.eq(total, real, "total 计数与全量一致")

    # 分组计数
    r = u.get("/api/search?limit=2&group=family")
    groups = (r.data or {}).get("groups") or []
    gsum = sum(g.get("count") or 0 for g in groups)
    R.eq(gsum, total, "分组计数合计等于总数")

    # 模糊模式
    r = u.get("/api/search?q=%E9%87%8F%E5%AD%90&mode=fuzzy&limit=5")
    R.check(r.status == 200, "模糊模式可用")

    # 无结果
    r = u.get("/api/search?q=zzzznotexist999xyz&limit=5")
    R.check(r.status == 200 and (r.data or {}).get("total") == 0,
            "无结果返回空列表而非报错")

    # 特殊字符不炸
    import urllib.parse as _up
    for q in ('"', "+", "()", "100%", "'", "\\", "　", "a b", "#", "&", "?"):
        r = u.get("/api/search?limit=3&q=" + _up.quote(q))
        R.check(r.status == 200, f"特殊字符查询不报错 ({q!r})",
                f"实际 {r.status}")

    # 超长查询
    r = u.get("/api/search?q=" + "A" * 500 + "&limit=3")
    R.check(r.status == 200, "超长查询不报错", f"实际 {r.status}")

    # 按标签检索
    r = u.get("/api/search?limit=3&tag=%E6%B5%8B%E8%AF%95")
    R.check(r.status == 200, "按标签检索可用")

    # 只看未归类
    r = u.get("/api/search?unfiled=1&limit=5")
    R.check(r.status == 200, "只看未归类可用")

    return ctx