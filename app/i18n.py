"""界面语言（服务端）。

一个请求用哪种语言，按这个顺序定：

  1. 登录用户自己的选择（users.lang）
  2. 浏览器记住的选择（cookie ad-lang，登录页上的语言开关）
  3. 请求头 Accept-Language
  4. 默认：简体中文

时区同理（见 timeutil.py）：用户设置 → X-Timezone 头 → APP_TZ。

只用 ContextVar 传递当前请求的语言，这样上百个返回消息的地方
不需要逐个改签名 —— 和 timeutil 的做法一致。

翻译表放在 app/i18n.json（由 scripts/build_i18n.py 生成），
键就是中文原文；找不到的就原样返回。这样「没说到的文案」不会变成空白，
最多是保持中文。

前端拿的是同一份词表（static/js/i18n.<lang>.js，也是这个脚本生成的），
所以服务端消息和前端界面永远用同一套译法。
"""
from __future__ import annotations

import json
import os
import re
from contextvars import ContextVar

_BASE = os.path.dirname(os.path.abspath(__file__))
_DATA_PATH = os.path.join(_BASE, "i18n.json")

# (代码, 自称) —— 顺序即前端下拉的顺序
LANGS: list[tuple[str, str]] = [
    ("zh-CN", "简体中文"),
    ("zh-TW", "繁體中文"),
    ("en", "English"),
    ("ja", "日本語"),
    ("ko", "한국어"),
    ("ru", "Русский"),
]
LANG_CODES = [c for c, _ in LANGS]
DEFAULT_LANG = "zh-CN"
COOKIE_NAME = "ad-lang"

# Accept-Language 的写法 → 我们的代码。
# 只认前缀，大小写不敏感；zh 单独区分简繁：tw/hk/mo 算繁体。
_ALIASES = {
    "zh-cn": "zh-CN", "zh-sg": "zh-CN", "zh-hans": "zh-CN", "zh": "zh-CN",
    "zh-tw": "zh-TW", "zh-hk": "zh-TW", "zh-mo": "zh-TW", "zh-hant": "zh-TW",
    "en": "en", "ja": "ja", "ko": "ko", "ru": "ru",
}

_DATA: dict = {}


def _load() -> dict:
    global _DATA
    if _DATA:
        return _DATA
    try:
        with open(_DATA_PATH, encoding="utf-8") as f:
            _DATA = json.load(f) or {}
    except Exception:
        _DATA = {}
    return _DATA


def table(lang: str) -> dict:
    """某语言的词表 {中文原文: 译文}；没有就返回空表。"""
    return (_load().get("tr") or {}).get(lang) or {}


def normalize_lang(name: str) -> str:
    """把 loose 写法的语言名归一到受支持的代码；不认识返回空串。"""
    s = (name or "").strip().lower().replace("_", "-")
    if not s:
        return ""
    if s in _ALIASES:
        return _ALIASES[s]
    base = s.split("-")[0]
    return _ALIASES.get(base, "")


def resolve_lang(accept_header: str, user_lang: str = "", cookie_lang: str = "") -> str:
    """用户偏好 → cookie → Accept-Language（按 q 值从高到低）→ 默认。"""
    for candidate in (user_lang, cookie_lang):
        picked = normalize_lang(candidate)
        if picked:
            return picked
    items: list[tuple[float, int, str]] = []
    for idx, part in enumerate((accept_header or "").split(",")):
        part = part.strip()
        if not part:
            continue
        bits = part.split(";")
        tag = bits[0].strip()
        q = 1.0
        for b in bits[1:]:
            b = b.strip()
            if b.startswith("q="):
                try:
                    q = float(b[2:])
                except ValueError:
                    q = 0.0
        items.append((-q, idx, tag))
    for _negq, _idx, tag in sorted(items):
        got = normalize_lang(tag)
        if got:
            return got
    return DEFAULT_LANG


# ---------------- 当前请求的语言 ----------------

_LANG: ContextVar[str] = ContextVar("request_lang", default=DEFAULT_LANG)


def set_lang(code: str) -> None:
    _LANG.set(code if code in LANG_CODES else DEFAULT_LANG)


def current_lang() -> str:
    return _LANG.get() or DEFAULT_LANG


def tr(text: str) -> str:
    """把中文原文翻成当前请求的语言；没收录的原样返回。"""
    if not text:
        return text
    lang = current_lang()
    if lang == DEFAULT_LANG:
        return text
    if lang == "zh-TW":
        # 繁体直接靠词表（OpenCC 生成），不走机器翻译
        return table(lang).get(text, text)
    t = table(lang)
    return t.get(text, text) if t else text


def trf(tpl: str, **kw) -> str:
    """带占位符的消息：先翻模板再代入变量。"""
    s = tr(tpl)
    for k, v in kw.items():
        s = s.replace("{" + str(k) + "}", str(v))
    return s


def tr_all(mapping: dict) -> dict:
    """整张字典都翻一遍（权限标签、角色名、动作名这种写死的映射表）。"""
    if current_lang() == DEFAULT_LANG:
        return dict(mapping)
    return {k: tr(v) for k, v in mapping.items()}


# ---------------- 静态页面的服务端翻译 ----------------
#
# 页面模板（login.html / index.html / …）是静态文件，直接吐给用户。
# 这里在服务端就把文字换成目标语言，避免「先闪一下中文再变」。
# 键的取法与前端 TH() 完全一致：只翻文本片段与 aria-label/title/placeholder/alt，
# 标签本身（class、id）一律不动 —— 机器翻译会连 class 名一起翻掉。

_RAW_BLOCKS = re.compile(r"(<(script|style)\b[\s\S]*?</\2>|<!--[\s\S]*?-->)", re.I)
_TAG_SPLIT = re.compile(r"(<[^>]*>)")
_ATTR = re.compile(r'\b(aria-label|title|placeholder|alt)="([^"]*)"')


def _norm(s: str) -> str:
    return " ".join(s.split())


def _text_run(chunk: str) -> str:
    core = _norm(chunk)
    if not core:
        return chunk
    got = tr(core)
    if got == core:
        return chunk
    lead = chunk[: len(chunk) - len(chunk.lstrip())]
    tail = chunk[len(chunk.rstrip()):]
    return lead + got + tail


def _attrs(tag: str) -> str:
    def rep(m: "re.Match[str]") -> str:
        val = _norm(m.group(2))
        if not val:
            return m.group(0)
        got = tr(val)
        if got == val:
            return m.group(0)
        return m.group(1) + '="' + got + '"'
    return _ATTR.sub(rep, tag)


def _translate_segment(seg: str) -> str:
    """翻一段不含 script/style 的 HTML：文本片段查表，标签只动属性值。"""
    out: list[str] = []
    for i, b in enumerate(_TAG_SPLIT.split(seg)):
        if not b:
            continue
        out.append(_text_run(b) if i % 2 == 0 else _attrs(b))
    return "".join(out)


def translate_html(html: str) -> str:
    """把一段 HTML 模板翻成当前语言（只换文本与属性值）。

    ⚠️ 不能用 `_RAW_BLOCKS.split()`：那个正则里带着捕获组
    （`<(script|style)…` 为了反向引用结束标签），split 会把捕获到的
    标签名也放进结果里 —— 英文界面上 `<script src=…></script>` 后面
    就凭空多出一个 "script" 字样的文本节点（2026-12-25 实测，
    出现在每页左上角）。用 finditer 自己切段就不会漏出来。
    """
    if not html or current_lang() == DEFAULT_LANG:
        return html
    out: list[str] = []
    pos = 0
    for m in _RAW_BLOCKS.finditer(html):
        if m.start() > pos:
            out.append(_translate_segment(html[pos:m.start()]))
        out.append(m.group(0))   # 脚本/样式/注释原样保留
        pos = m.end()
    if pos < len(html):
        out.append(_translate_segment(html[pos:]))
    return "".join(out)
