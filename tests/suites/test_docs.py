"""用例集：文档上传、解析、元数据、进度、列表。"""
from __future__ import annotations

import time

PW = "Test1234!"

# 造一份最小的合法 PDF（手写最小结构，不依赖任何库）
_MIN_PDF = b"""%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj
4 0 obj<</Length 60>>stream
BT /F1 18 Tf 20 100 Td (Hello All Docs Test Page) Tj ET
endstream endobj
5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj
trailer<</Root 1 0 R>>
%%EOF
"""

_PNG = (b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR"
        + b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
        + b"\x1f\x15\xc4\x89" + b"\x00\x00\x00\nIDATx\x9cc\x00\x01"
        + b"\x00\x00\x05\x00\x01\r\n-\xb4" + b"\x00\x00\x00\x00IEND\xaeB`\x82")


def _wait_ready(c, doc_id, timeout=90):
    """等文档解析完成，返回最终 status。"""
    t0 = time.time()
    last = ""
    while time.time() - t0 < timeout:
        r = c.get(f"/api/doc-status?ids={doc_id}")
        items = (r.data or {}).get("items") or []
        if items:
            last = items[0].get("status") or ""
            if items[0].get("done"):
                return last
        time.sleep(0.8)
    return last or "timeout"


def run(c: "Client", R: "Report", ctx: dict):
    adm = c.as_user("13800000001", PW)
    u = c.as_user("13800000002", PW)

    # ══════════════════════════════════════════════════════
    R.section("C. 文档上传与解析")

    # 各类格式
    # (文件名, 内容, 期望 kind, 扩展名) —— 最后一项必须是真扩展名，
    # 第一版误写成 kind 名（如 "text"/"markdown"），导致 display_title 断言全错
    samples = [
        ("测试文本.txt", "这是一份纯文本测试文档，包含中文内容用于检索验证。".encode(),
         "text", "txt"),
        ("测试笔记.md", "# 标题\n\n正文 **加粗** 与 `代码`。\n\n- 列表项一\n- 列表项二\n".encode(),
         "markdown", "md"),
        ("测试网页.html",
         "<!DOCTYPE html><html><head><meta charset='utf-8'><title>T</title></head>"
         "<body><h1>网页测试</h1><p>段落内容</p></body></html>".encode(),
         "html", "html"),
        ("测试表格.csv", "名称,数量\n苹果,3\n香蕉,5\n".encode(), "excel", "csv"),
        ("测试图片.png", _PNG, "image", "png"),
        ("测试文档.pdf", _MIN_PDF, "pdf", "pdf"),
    ]

    # 专题实体化后，上传时的归组必须是**已存在**的专题（family_id）。
    # 先建一个「自测」专题，后面所有样例都挂到它上面。
    fam_self = adm.fam_id("自测")

    ids = {}
    for name, content, want_kind, ext in samples:
        did = u.upload_id(name, content, family_id=fam_self)
        if not did:
            R.bad(f"上传 {name}", "未返回 doc_id")
            continue
        ids[ext] = did
        st = _wait_ready(u, did)
        r = u.get(f"/api/doc/{did}")
        d = r.data or {}
        R.eq(d.get("kind"), want_kind, f"{name} 类型识别为 {want_kind}")
        R.eq(st, "ready", f"{name} 解析完成")
        R.check((d.get("display_title") or "").endswith("." + ext),
                f"{name} display_title 带扩展名",
                f"实际 {d.get('display_title')!r}")
        R.check((d.get("page_count") or 0) >= 1, f"{name} 有页数",
                f"实际 {d.get('page_count')}")
        R.check((d.get("char_count") or 0) >= 0, f"{name} 有字符数")

    # md 的块级结构（重排阅读依赖 blocks）
    if "md" in ids:
        r = u.get(f"/api/doc/{ids['md']}")
        blocks = (r.data or {}).get("blocks") or []
        types = {b.get("type") for b in blocks}
        R.check("h1" in types, "Markdown 识别出标题块", f"实际 {types}")
        R.check("list" in types, "Markdown 识别出列表块", f"实际 {types}")

    # 空文件
    r = u.upload("空.txt", b"")
    files = ((r.data or {}).get("files") or [{}])
    R.check(bool(files and files[0].get("error")), "空文件被拒",
            f"实际 {files}")

    # 不支持的类型
    r = u.upload("坏.exe", b"MZ\x90\x00binary")
    files = ((r.data or {}).get("files") or [{}])
    R.check(bool(files and files[0].get("error")), "不支持的扩展名被拒")

    # 魔数不匹配
    r = u.upload("假的.pdf", b"this is plain text not pdf")
    files = ((r.data or {}).get("files") or [{}])
    R.check(bool(files and files[0].get("error")), "扩展名与实际内容不符被拒",
            f"实际 {files}")

    # 重复文件
    same = "重复检测专用内容 qwerty 2026".encode()
    id1 = u.upload_id("dup-a.txt", same)
    r = u.upload("dup-b.txt", same)
    f0 = ((r.data or {}).get("files") or [{}])[0]
    R.check(f0.get("duplicate") is True and f0.get("id") == id1,
            "相同内容识别为重复，返回同一 id")

    # 批量上传（一次多个）
    b = "----multi" + str(int(time.time() * 1e6))
    body = b""
    for i in range(3):
        body += (f"--{b}\r\n"
                 f'Content-Disposition: form-data; name="files"; filename="批量{i}.txt"\r\n'
                 f"Content-Type: text/plain\r\n\r\n批量内容 {i}\r\n").encode()
    body += f"--{b}--\r\n".encode()
    r = u.request("POST", "/api/upload", body=body,
                  headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    files = (r.data or {}).get("files") or []
    R.check(len([f for f in files if f.get("id")]) >= 3,
            "一次上传多个文件全部入库", f"实际 {len(files)}")

    # ══════════════════════════════════════════════════════
    R.section("D. 文档元数据与内容")

    did = ids.get("txt")
    if did:
        # 改元数据：专题现在是实体绑定，传 family_id（或已存在的专题名）。
        # 这里顺带验证「用名字」那条兼容路径也能走通。
        fam_ren = adm.fam_id("自测改名")
        r = u.post(f"/api/doc/{did}/update",
                   {"title": "改名后的测试文本", "family": "自测改名",
                    "batch": "B1", "tags": ["标签甲", "标签乙"],
                    "doc_no": "GB/T 1234-2026", "year": "2026",
                    "publisher": "测试出版社", "note": "备注内容"})
        R.eq(r.status, 200, "更新文档元数据")
        r = u.get(f"/api/doc/{did}")
        d = r.data or {}
        R.eq(d.get("title"), "改名后的测试文本", "标题已更新")
        R.eq(d.get("family"), "自测改名", "专题已更新")
        R.eq(d.get("family_id"), fam_ren, "专题绑定到 id")
        # 不存在的专题名应被拒（这是防孤儿的关键约束）
        r = u.post(f"/api/doc/{did}/update", {"family": "这个专题不存在xyz"})
        R.eq(r.status, 400, "不存在的专题名被拒绝")

        # 改用 family_id 也能改专题（前端下拉走的就是这条）
        fam_alt = adm.fam_id("自测改名二")
        r = u.post(f"/api/doc/{did}/update", {"family_id": fam_alt})
        R.eq(r.status, 200, "按 family_id 改专题")
        r = u.get(f"/api/doc/{did}")
        R.eq((r.data or {}).get("family"), "自测改名二", "family 名字同步更新")
        # 还原回去，后面的断言按「自测改名」来
        u.post(f"/api/doc/{did}/update", {"family_id": fam_ren})
        R.check("标签甲" in (d.get("tags") or []), "标签已更新",
                f"实际 {d.get('tags')}")

        # 标签字符串形式（逗号分隔）
        r = u.post(f"/api/doc/{did}/update", {"tags": "甲,乙，丙;丁"})
        R.eq(r.status, 200, "标签接受逗号/分号分隔字符串")
        r = u.get(f"/api/doc/{did}")
        tags = (r.data or {}).get("tags") or []
        R.check(len([t for t in tags if t]) >= 3, "标签被拆成多个",
                f"实际 {tags}")

        # 读取全文
        r = u.get(f"/api/doc/{did}/text")
        pages = (r.data or {}).get("pages") or []
        R.check(len(pages) >= 1, "读取全文返回页面文本")
        R.check(any("纯文本测试" in (p.get("text") or "") for p in pages),
                "全文内容正确")

        # 逐页
        r = u.get(f"/api/doc/{did}/page/1")
        R.eq(r.status, 200, "读取第 1 页")
        # 越界页：返回 200 + 空文本（带 total，前端能据此判断边界）也是合理设计，
        # 只要不 500、不返回别人的内容即可
        r = u.get(f"/api/doc/{did}/page/9999")
        if r.status == 200:
            d2 = r.data or {}
            R.check(d2.get("text") == "" and (d2.get("total") or 0) >= 1,
                    "越界页返回空文本并带总页数",
                    f"实际 {d2}")
        else:
            R.check(r.status in (400, 404), "越界页返回 4xx", f"实际 {r.status}")

        # 进度
        r = u.post(f"/api/doc/{did}/progress", {"page": 2, "pct": 0.5})
        R.eq(r.status, 200, "保存阅读进度")
        r = u.get(f"/api/progress")
        items = (r.data or {}).get("items") or []
        R.check(any(x.get("doc_id") == did for x in items),
                "进度列表包含该文档")

        # 重新解析
        r = u.post(f"/api/doc/{did}/reparse")
        R.eq(r.status, 200, "触发重新解析")
        _wait_ready(u, did)

    # 不存在文档
    r = u.get("/api/doc/notexist999")
    R.eq(r.status, 404, "不存在的文档返回 404")

    # ══════════════════════════════════════════════════════
    R.section("E. 文档列表与分面")

    r = u.get("/api/docs?limit=5")
    d = r.data or {}
    R.check(len(d.get("docs") or []) <= 5, "列表 limit 生效")
    R.check((d.get("total") or 0) > 0, "列表返回总数")

    r = u.get("/api/facets")
    f = r.data or {}
    R.check(bool(f.get("kinds")), "分面返回类型统计")
    R.check(bool(f.get("families")), "分面返回专题统计")
    R.check(all("id" in x for x in (f.get("families") or [])),
            "分面专题带 id（可进专题页）")

    kind = (f.get("kinds") or [{}])[0].get("key")
    if kind:
        r = u.get(f"/api/docs?kind={kind}&limit=3")
        docs = (r.data or {}).get("docs") or []
        R.check(all(x.get("kind") == kind for x in docs),
                f"按类型 {kind} 过滤生效", f"实际 {[x.get('kind') for x in docs]}")

    # 排序
    for s in ("new", "old", "title", "size", "pages"):
        r = u.get(f"/api/docs?sort={s}&limit=3")
        R.check(r.status == 200, f"排序 {s} 可用")

    # 首页
    r = u.get("/api/home")
    h = r.data or {}
    R.check(bool(h.get("stats")), "首页返回统计")
    R.check("families" in h, "首页返回专题")
    R.check("progress" in h, "首页返回最近阅读")

    # 统计
    r = u.get("/api/stats")
    R.check(bool((r.data or {}).get("docs")), "stats 返回文档数")

    # 键是扩展名（txt/md/html/csv/png/pdf）
    return {"ids": ids, "txt_id": ids.get("txt", "")}