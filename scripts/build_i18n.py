#!/usr/bin/env python3
"""生成多语言词表：app/i18n.json + static/js/i18n.<lang>.js

词表是「中文原文 → 译文」的扁平映射，键的取法：

  前端  static/js/*.js 里 T()/TF()/TH() 的模板参数 + static/*.html 的文本/属性
        （由 scripts/extract_i18n.js 抽，规则和服务端 i18n.translate_html 一致）
  服务端 app/*.py 里的 HTTPException / out(msg) / 各类 *Error 消息与标签表

译文来源：
  zh-TW  OpenCC（s2twp：台湾用词 + 繁体），不经过机器翻译
  其它   Google Translate 网页接口（经本机代理，见 PROXY）
         专有名词先换成占位符再送翻，回来再换回固定译法，避免同一术语
         在不同句子里被翻成不同词（专题/合集/批次/标签/令牌/智能体/回收站）

用法：
    python3 scripts/build_i18n.py            # 只补缺
    python3 scripts/build_i18n.py --force    # 全部重翻
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.parse

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, "app", "i18n.json")
JS_OUT_DIR = os.path.join(BASE, "static", "js")
PROXY = os.environ.get("I18N_PROXY", "http://127.0.0.1:15732")
TARGETS = ["zh-TW", "en", "ja", "ko", "ru"]

CJK = re.compile(r"[\u4e00-\u9fff]")
PLACEHOLDER = re.compile(r"\{[0-9A-Za-z_]+\}")

# 术语表：先换成 \u0001N\u0001 形式的占位符送翻，回来再换成固定译法。
# 机器翻译对单词级术语很不稳定（同一个「专题」能翻出 topic/subject/theme 三种），
# 固定下来以后整站用词才统一。
TERMS = {
    "zh-TW": {},  # 繁体不走 MT，不需要占位
    "en": {
        "全文档": "All Docs",
        "专题": "Collection", "合集": "List", "批次": "Batch", "标签": "Tag",
        "令牌": "Token", "智能体": "Agent", "回收站": "Trash", "分享": "Share",
    },
    "ja": {
        "全文档": "All Docs",
        "专题": "コレクション", "合集": "リスト", "批次": "バッチ", "标签": "タグ",
        "令牌": "トークン", "智能体": "エージェント", "回收站": "ゴミ箱", "分享": "共有",
    },
    "ko": {
        "全文档": "All Docs",
        "专题": "컬렉션", "合集": "목록", "批次": "배치", "标签": "태그",
        "令牌": "토큰", "智能体": "에이전트", "回收站": "휴지통", "分享": "공유",
    },
    # 俄语要变形（тема → темы/теме/тему），占位符只能给出主格，拼出来反而错，
    # 所以只保护品牌名，术语让机器翻译自己按语境变格。
    "ru": {"全文档": "All Docs"},
}


def collect_frontend_keys() -> list[str]:
    js = os.path.join(BASE, "scripts", "extract_i18n.js")
    env = dict(os.environ)
    env.setdefault("NODE_PATH", "/tmp/jsx/node_modules")
    p = subprocess.run(["node", js], capture_output=True, env=env)
    if p.returncode != 0:
        print(p.stderr.decode("utf-8", "replace"), file=sys.stderr)
        raise SystemExit("extract_i18n.js 失败")
    return json.loads(p.stdout.decode("utf-8"))


# 服务端消息的形状：HTTPException(status, "…")、out(x, msg="…")、
# *Error("…")、{"msg": …}、常量字典里的值。
SRV_PATTERNS = [
    r'(?:HTTPException)\s*\(\s*\d+\s*,\s*f?["\']([^"\']+)["\']',
    r'(?:FamilyError|UserError|ValidationError|ValueError|StorageError|RuntimeError)\s*\(\s*f?["\']([^"\']+)["\']',
    r'["\']msg["\']\s*:\s*f?["\']([^"\']+)["\']',
    r'msg\s*=\s*f?["\']([^"\']+)["\']',
    r'^\s*(?:["\'][A-Za-z_]+["\']|[A-Z][A-Z0-9_]*)\s*:\s*["\']([^"\']+)["\']\s*,?\s*$',
]


def collect_server_keys() -> list[str]:
    keys: set[str] = set()
    app_dir = os.path.join(BASE, "app")
    for fn in sorted(os.listdir(app_dir)):
        if not fn.endswith(".py") or fn == "i18n.py":
            continue
        src = open(os.path.join(app_dir, fn), encoding="utf-8").read()
        for pat in SRV_PATTERNS:
            for m in re.finditer(pat, src, flags=re.M):
                v = m.group(1)
                if CJK.search(v) and "\n" not in v:
                    keys.add(v)
    # f-string 消息里的固定片段（HTTPException(400, f"…{x}…")）单独收
    extra = [
        "不支持的文件类型 .{0}", "专题「{0}」不存在。请先到「专题」分页创建，或从下拉里选一个已有专题。",
        "专题「{0}」不存在。请先到专题页创建，或从下拉里选一个已有专题。",
        "专题名不超过 {0} 字", "密码至少 {0} 位", "未知权限：{0}",
        "需要「{0}」权限", "需要「{0}」权限，请联系管理员",
        "请求太频繁，请 {0} 秒后再试", "输错次数过多，请{0}后再试",
        "注册太频繁，请{0}后再试", "用户名或密码不正确（还可试 {0} 次）",
        "约 {0} 分钟", "{0} 秒",
    ]
    keys.update(extra)
    return sorted(keys)


def protect(text: str, terms: dict[str, str]) -> str:
    """把术语换成 QZ0ZQ 这种纯 ASCII 占位符。

    试过用 ⟦…⟧ 包起来，机器翻译有时会把符号本身弄丢（「⟦Topic⟧」变成
    「⟦topics⟧」甚至只剩半边），换回术语时对不上。纯大写字母+数字的
    占位符 MT 基本原样保留，且不会和正文里的字混在一起。
    """
    if not terms:
        return text
    for i, name in enumerate(sorted(terms, key=len, reverse=True)):
        text = text.replace(name, f"QZ{i}ZQ")
    return text


def restore(text: str, terms: dict[str, str]) -> str:
    if not terms:
        return text
    for i, name in enumerate(sorted(terms, key=len, reverse=True)):
        text = text.replace(f"QZ{i}ZQ", terms[name])
    return text


def translate(texts: list[str], tl: str) -> list[str]:
    terms = TERMS.get(tl, {})
    out: list[str] = []
    BATCH = 30
    for i in range(0, len(texts), BATCH):
        chunk = [protect(t, terms) for t in texts[i:i + BATCH]]
        url = ("https://translate.googleapis.com/translate_a/t?client=gtx&sl=zh-CN&tl="
               + tl + "&" + "&".join("q=" + urllib.parse.quote(t) for t in chunk))
        raw = ""
        for _attempt in range(4):
            p = subprocess.run(["curl", "-s", "-m", "60", "-x", PROXY, url],
                               capture_output=True)
            raw = p.stdout.decode("utf-8", "replace")
            if raw.strip().startswith("["):
                break
        try:
            got = json.loads(raw)
        except Exception:
            got = []
        if not isinstance(got, list):
            got = []
        for j, src in enumerate(texts[i:i + BATCH]):
            tr = got[j] if j < len(got) and isinstance(got[j], str) else ""
            tr = restore(tr, terms) if tr else ""
            # 占位符对不上 or 没翻出来 → 保留中文原样（至少不会漏变量）
            if not tr or sorted(PLACEHOLDER.findall(src)) != sorted(PLACEHOLDER.findall(tr)):
                tr = src
            out.append(tr)
        print(f"  {tl}: {min(i + BATCH, len(texts))}/{len(texts)}", file=sys.stderr)
    return out


def zh_tw(texts: list[str]) -> list[str]:
    """繁体用 OpenCC（s2twp = 台湾正体 + 用词转换），不走机器翻译。"""
    try:
        import opencc
    except ImportError:
        print("缺 opencc：pip install opencc-python-reimplemented", file=sys.stderr)
        raise SystemExit(1)
    cc = opencc.OpenCC("s2twp")
    # 品牌名「全文档」在台湾用字里是「全文檔」，不是「全文件」
    return [cc.convert(t.replace("全文档", "全文檔")) for t in texts]


def write_js_tables(data: dict) -> None:
    """写出 static/js/i18n.<lang>.js，前端用 <script> 同步加载。"""
    # 旧文件先清掉，避免删语言后残留
    for fn in os.listdir(JS_OUT_DIR):
        if fn.startswith("i18n.") and fn.endswith(".js") and fn != "i18n.js":
            os.remove(os.path.join(JS_OUT_DIR, fn))
    for lang in TARGETS:
        tbl = (data.get("tr") or {}).get(lang) or {}
        path = os.path.join(JS_OUT_DIR, f"i18n.{lang}.js")
        body = ("window.__I18N__ = " + json.dumps(tbl, ensure_ascii=False, separators=(",", ":"))
                + ";\n")
        with open(path, "w", encoding="utf-8") as f:
            f.write(body)
        print(f"  written static/js/i18n.{lang}.js ({len(tbl)} 条, {len(body)} 字节)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    fe = collect_frontend_keys()
    sv = collect_server_keys()
    keys = sorted(set(fe) | set(sv))
    print(f"frontend {len(fe)} + server {len(sv)} → unique {len(keys)}")

    data: dict = {"langs": TARGETS, "tr": {}}
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            data = json.load(f) or data
    data.setdefault("langs", TARGETS)
    data.setdefault("tr", {})

    for tl in TARGETS:
        table = data["tr"].setdefault(tl, {})
        missing = [k for k in keys if args.force or k not in table]
        if not missing:
            print(f"{tl}: 无需补充")
            continue
        print(f"{tl}: 需翻译 {len(missing)} 条")
        got = zh_tw(missing) if tl == "zh-TW" else translate(missing, tl)
        for k, v in zip(missing, got):
            table[k] = v

    keep = set(keys)
    for tl in data["tr"]:
        data["tr"][tl] = {k: v for k, v in data["tr"][tl].items() if k in keep}
    data["keys"] = len(keep)
    apply_overrides(data)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0, sort_keys=True)
    print(f"written {OUT} ({os.path.getsize(OUT)} bytes)")
    write_js_tables(data)




# 机器翻译对短标签和术语很不稳（查看→Check、份→servings、关闭→closure、
# 有效→efficient、版心→version heart…），这些常用词单独定死。
# 应用时机在 MT 之后（见 apply_overrides），重跑 --force 也不会被覆盖。
OVERRIDES: dict[str, dict[str, str]] = {
    "en": {
        "查看": "View", "关闭": "Close", "确定": "OK", "份": "docs",
        "{0} 份": "{0} docs", "份数": "Count", "专题数": "Collections",
        "文档数": "Documents", "年份": "Year", "状态": "Status",
        "类型": "Type", "标题": "Title", "大小": "Size", "页数": "Pages",
        "编号": "ID", "备注": "Notes", "原因": "Reason", "动作": "Action",
        "详情": "Details", "最新": "Newest", "最早": "Oldest",
        "全部": "All", "全部文档": "All documents", "全部类型": "All types",
        "全部状态": "All statuses", "全部时间": "All time", "全部动作": "All actions",
        "上传": "Upload", "下载": "Download", "分享": "Share", "删除": "Delete",
        "编辑": "Edit", "创建": "Create", "新建": "New", "保存": "Save",
        "取消": "Cancel", "复制": "Copy", "是": "Yes", "否": "No", "无": "None",
        "我": "Me", "我的": "My", "读过": "Read", "书架": "Shelf", "目录": "Contents",
        "检索": "Search", "筛选": "Filter", "排序": "Sort",
        "按专题": "By collection", "按批次": "By batch", "按类型": "By type",
        "按年份": "By year", "按月份": "By month", "按标题": "By title",
        "按大小": "By size", "按页数": "By pages",
        "模糊": "Fuzzy", "精确": "Exact", "检索方式": "Search mode",
        "全屏演示": "Fullscreen", "夜读": "Dark", "纸白": "Paper", "米黄": "Cream",
        "阅读": "Read", "在线浏览": "Read online", "原文版面": "Original layout",
        "重排阅读": "Reflow", "字号": "Font size", "行距": "Line spacing",
        "版心": "Margins", "版心已还原": "Margins reset", "缩放": "Zoom",
        "放大": "Zoom in", "缩小": "Zoom out", "整页": "Fit page",
        "宽": "Wide", "窄": "Narrow", "中": "Medium",
        "管理员": "Admin", "普通用户": "User", "只读用户": "Viewer",
        "内部可见": "Internal", "仅管理员": "Admins only",
        "课程": "Course", "研讨": "Seminar", "系列": "Series",
        "项目": "Project", "其他": "Other",
        "已停用": "Disabled", "停用": "Disable", "启用": "Enable", "已启用": "Enabled",
        "有效": "Active", "已失效": "Expired", "已过期": "Expired",
        "即将过期": "Expiring soon", "剩余": "Remaining", "永久": "Permanent",
        "永久有效": "Never expires", "有效期": "Expiry", "过期时间": "Expires at",
        "访问记录": "Visit log", "操作记录": "Activity",
        "操作详情": "Activity details", "审计": "Audit", "审计记录": "Audit log",
        "统计": "Statistics", "系统管理": "Administration",
        "已吊销": "Revoked", "签发令牌": "Issue token", "重置令牌": "Reset token",
        "复制令牌": "Copy token", "接入 AI": "Connect AI", "提示词": "Prompt",
        "调用次数": "Calls", "我的调用记录": "My calls",
        "已移入回收站": "Moved to trash", "彻底删除": "Delete permanently",
        "已彻底删除": "Permanently deleted", "恢复": "Restore", "已恢复": "Restored",
        "回滚": "Roll back", "已归档": "Archived", "归档": "Archive",
        "待归类": "Needs review", "改名/合并": "Rename / merge",
        "加标签": "Add tags", "追加标签": "Add tags", "设置批次": "Set batch",
        "所属用户": "Owner", "创建时间": "Created", "占用空间": "Storage used",
        "文档总数": "Documents", "总页数": "Pages", "字符数": "Characters",
        "{0} 字": "{0} chars", "{0} 字符": "{0} chars", "{0} 秒": "{0}s",
        "{0} 个文件{1}": "{0} files{1}", "最近 7 天": "Last 7 days",
        "最近 1 天": "Last 1 day", "无标题结构": "No headings",
        "无分页": "No pages", "我的分享": "My shares", "我的合集": "My lists",
        "我上传的": "My uploads", "我读过的": "My reading",
        "确认密码": "Confirm password", "确认新密码": "Confirm new password",
        "至少 6 位": "At least 6 characters", "查看详情": "View details",
        "查看文字": "Show text", "查看结果": "View results",
        "查看专题内容": "Open collection", "查找专题": "Search collections",
        "已入库": "Ingested", "入库": "Ingest", "入库时间": "Ingested at",
        "最近入库": "Recently added", "全文档首页": "All Docs home",
        "开始入库": "Start ingest", "拖入文件": "Drop files",
        "支持批量拖入": "Drop files here", "松手即入库": "Drop to upload",
        "打开该文档": "Open document", "上传者": "Uploader", "失败原因": "Failure reason",
        "密码不正确": "Incorrect password", "原密码不正确": "Current password is incorrect",
        "应用": "Apply", "收藏": "Save", "收藏到合集": "Save to list",
        "加入合集": "Add to list", "删除合集": "Delete list", "新建合集": "New list",
        "合集": "List", "合集名称": "List name", "合集已创建": "List created",
        "暂无合集": "No lists yet", "暂无专题": "No collections yet",
        "还没有合集": "No lists yet", "还没有专题": "No collections yet",
        "新建专题": "New collection", "编辑专题": "Edit collection",
        "删除专题": "Delete collection", "专题": "Collection", "专题不存在": "Collection not found",
        "专题加载失败": "Failed to load collection",
        "同专题": "Same collection", "归入专题": "Add to collection",
        "分享专题": "Share collection", "其他专题": "Other collections",
        "返回专题": "Back to collection", "切换视图": "Switch view",
        "切换明暗": "Toggle theme", "收起侧栏": "Collapse sidebar",
        "展开更多": "Show more", "载入更多": "Load more", "载入中…": "Loading…",
        "加载中…": "Loading…", "加载失败": "Failed to load",
        "处理中…": "Working…", "生成中…": "Generating…", "校验中…": "Verifying…",
        "正在排版…": "Typesetting…", "正在替换…": "Replacing…",
        "上传中…": "Uploading…", "保存中…": "Saving…", "打开中…": "Opening…",
        "登录中…": "Signing in…", "注册中…": "Registering…",
        "跟随浏览器": "Follow browser", "界面语言": "Interface language",
        "界面语言与时区": "Language & time zone", "时区": "Time zone",
        "保存失败": "Failed to save", "不支持的语言": "Unsupported language",
        "不支持的时区": "Unsupported time zone",
        # 热榜 / 顶栏导航（2026-12-25）
        "热榜": "Hot", "热门专题": "Top collections", "热门文档": "Most-read documents",
        "专题 · 全文档": "Collections · All Docs", "热榜 · 全文档": "Hot · All Docs",
        "专题总览": "All collections", "主导航": "Main navigation", "发现": "Discover",
        "时间范围": "Time range", "24 小时": "24 hours", "最近 24 小时": "Last 24 hours",
        "{0} 人看过": "{0} readers", "人看过": "readers", "{0} 次": "{0} times",
        "最近 {0} 天 · {1} 人 · {2} 次浏览 · {3} 次下载":
            "Last {0} days · {1} people · {2} views · {3} downloads",
        "热榜加载失败": "Failed to load the hot list",
        "这段时间还没有人看文档": "No one has read any document in this period",
        "按「看过的人数」为主，也看浏览与下载次数：一个人反复刷不会把一份文档顶上去。数据来自真实的打开与下载，最近 {0} 天。":
            "Ranked mainly by number of readers, and also counting views and downloads: "
            "one person reloading cannot push a document up. Based on real opens and downloads "
            "in the last {0} days.",
    },
    "ja": {
        "查看": "表示", "关闭": "閉じる", "份": "件", "{0} 份": "{0} 件",
        "最新": "最新", "最早": "最古", "全部": "すべて", "标题": "タイトル",
        "年份": "年", "状态": "状態", "类型": "種類", "有效": "有効",
        "已入库": "登録済み", "入库": "登録", "版心": "版面", "份数": "件数",
        "管理员": "管理者", "普通用户": "一般ユーザー", "内部可见": "内部のみ",
        "研讨": "セミナー", "课程": "コース", "项目": "プロジェクト",
        "查看详情": "詳細を見る", "已停用": "無効", "停用": "無効にする",
        "启用": "有効にする", "已启用": "有効", "已过期": "期限切れ",
        "永久有效": "無期限", "最近入库": "最近追加", "我的分享": "自分の共有",
        "我的合集": "自分のリスト", "我上传的": "自分のアップロード",
        "我读过的": "読んだもの", "确认密码": "パスワード確認",
        "热榜": "人気", "热门专题": "人気のコレクション", "热门文档": "人気のドキュメント",
        "专题 · 全文档": "コレクション · All Docs", "热榜 · 全文档": "人気 · All Docs",
        "专题总览": "コレクション一覧", "主导航": "メインナビゲーション", "发现": "見つける",
        "时间范围": "期間", "24 小时": "24時間", "最近 24 小时": "過去 24 時間",
        "{0} 人看过": "{0} 人が閲覧", "人看过": "人が閲覧", "{0} 次": "{0} 回",
        "最近 {0} 天 · {1} 人 · {2} 次浏览 · {3} 次下载":
            "過去 {0} 日 · {1} 人 · 閲覧 {2} 回 · ダウンロード {3} 回",
        "热榜加载失败": "人気ランキングの読み込みに失敗しました",
        "这段时间还没有人看文档": "この期間にまだ誰も文書を読んでいません",
        "按「看过的人数」为主，也看浏览与下载次数：一个人反复刷不会把一份文档顶上去。数据来自真实的打开与下载，最近 {0} 天。":
            "「閲覧した人数」を主軸に、閲覧回数とダウンロード回数も考慮。一人が何度開いても順位は上がりません。実際の閲覧とダウンロードの記録に基づく、過去 {0} 日間。",
    },
    "ko": {
        "查看": "보기", "关闭": "닫기", "份": "개", "{0} 份": "{0} 개",
        "最新": "최신", "最早": "오래된", "全部": "전체", "标题": "제목",
        "年份": "연도", "状态": "상태", "类型": "유형", "有效": "활성",
        "已入库": "등록됨", "入库": "등록", "版心": "판면", "份数": "개수",
        "管理员": "관리자", "普通用户": "일반 사용자", "内部可见": "내부 공개",
        "研讨": "세미나", "课程": "강좌", "项目": "프로젝트",
        "查看详情": "상세 보기", "已停用": "사용 중지됨", "停用": "사용 중지",
        "启用": "사용", "已启用": "사용 중", "已过期": "만료됨",
        "永久有效": "무기한", "最近入库": "최근 추가", "我的分享": "내 공유",
        "我的合集": "내 목록", "我上传的": "내 업로드", "我读过的": "읽은 문서",
        "确认密码": "비밀번호 확인", "跟随浏览器": "브라우저 따르기",
        "界面语言": "인터페이스 언어", "界面语言与时区": "언어 및 시간대",
        "时区": "시간대", "保存失败": "저장 실패",
        "热榜": "인기", "热门专题": "인기 컬렉션", "热门文档": "인기 문서",
        "专题 · 全文档": "컬렉션 · All Docs", "热榜 · 全文档": "인기 · All Docs",
        "专题总览": "컬렉션 전체", "主导航": "주 내비게이션", "发现": "둘러보기",
        "时间范围": "기간", "24 小时": "24시간", "最近 24 小时": "최근 24시간",
        "{0} 人看过": "{0}명 열람", "人看过": "명 열람", "{0} 次": "{0}회",
        "最近 {0} 天 · {1} 人 · {2} 次浏览 · {3} 次下载":
            "최근 {0}일 · {1}명 · 조회 {2}회 · 다운로드 {3}회",
        "热榜加载失败": "인기 목록을 불러오지 못했습니다",
        "这段时间还没有人看文档": "이 기간에는 아직 읽은 문서가 없습니다",
        "按「看过的人数」为主，也看浏览与下载次数：一个人反复刷不会把一份文档顶上去。数据来自真实的打开与下载，最近 {0} 天。":
            "「열람한 사람 수」를 기준으로 조회수와 다운로드 횟수도 반영합니다. 한 사람이 여러 번 열어도 순위가 올라가지 않습니다. 실제 열기와 다운로드 기록 기준, 최근 {0}일.",
    },
    "ru": {
        "查看": "Просмотр", "关闭": "Закрыть", "份": "шт.", "{0} 份": "{0} шт.",
        "最新": "Новые", "最早": "Старые", "全部": "Все", "标题": "Название",
        "年份": "Год", "状态": "Статус", "类型": "Тип", "有效": "Активна",
        "已入库": "Загружено", "入库": "Загрузка", "版心": "Поля", "份数": "Количество",
        "管理员": "Админ", "普通用户": "Пользователь", "内部可见": "Внутренний",
        "研讨": "Семинар", "课程": "Курс", "项目": "Проект",
        "查看详情": "Подробнее", "已停用": "Отключён", "停用": "Отключить",
        "启用": "Включить", "已启用": "Включён", "已过期": "Истёк",
        "永久有效": "Бессрочно", "最近入库": "Недавно добавленные",
        "我的分享": "Мои ссылки", "我的合集": "Мои списки",
        "我上传的": "Мои загрузки", "我读过的": "Прочитанное",
        "确认密码": "Подтвердите пароль", "关闭目录": "Закрыть оглавление",
        "跟随浏览器": "Как в браузере", "界面语言": "Язык интерфейса",
        "界面语言与时区": "Язык и часовой пояс", "时区": "Часовой пояс",
        "保存失败": "Не удалось сохранить",
        "热榜": "Популярное", "热门专题": "Популярные темы", "热门文档": "Популярные документы",
        "专题 · 全文档": "Темы · All Docs", "热榜 · 全文档": "Популярное · All Docs",
        "专题总览": "Все темы", "主导航": "Главная навигация", "发现": "Обзор",
        "时间范围": "Период", "24 小时": "24 часа", "最近 24 小时": "За 24 часа",
        "{0} 人看过": "{0} читателей", "人看过": "читателей", "{0} 次": "{0} раз",
        "最近 {0} 天 · {1} 人 · {2} 次浏览 · {3} 次下载":
            "За {0} дн. · {1} чел. · {2} просмотров · {3} загрузок",
        "热榜加载失败": "Не удалось загрузить популярное",
        "这段时间还没有人看文档": "За этот период никто ещё не читал документы",
        "按「看过的人数」为主，也看浏览与下载次数：一个人反复刷不会把一份文档顶上去。数据来自真实的打开与下载，最近 {0} 天。":
            "В первую очередь по числу читателей, с учётом просмотров и загрузок: повторные открытия "
            "одним человеком не поднимают документ. По реальным открытиям и загрузкам за {0} дн.",
    },
}


def apply_overrides(data: dict) -> None:
    for lang, pairs in OVERRIDES.items():
        table = (data.get("tr") or {}).get(lang)
        if not table:
            continue
        for k, v in pairs.items():
            if k in table:
                table[k] = v


if __name__ == "__main__":
    main()
