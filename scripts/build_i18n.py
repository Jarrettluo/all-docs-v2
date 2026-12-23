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

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0, sort_keys=True)
    print(f"written {OUT} ({os.path.getsize(OUT)} bytes)")
    write_js_tables(data)


if __name__ == "__main__":
    main()
