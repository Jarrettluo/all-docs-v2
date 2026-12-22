"""测试台架：HTTP 客户端 + 断言 + 用例注册。

为什么要有这一层：
之前 test_core.py 每个用例都在手写 urllib 调用、手写 PASS/FAIL 计数，
加一类测试就要复制一遍样板，于是「只在出过问题的地方加测试」——
覆盖面永远追不上功能。抽出台架后，写新用例只需要一行断言。

设计取舍：
- 不引 pytest。这个项目零构建、纯 Python，装 pytest 就为跑几个用例
  不划算，而且我要能在生产机上直接 python3 tests/run_all.py 验一遍。
- 断言即记录。每个 ok()/bad() 都进结果表，报告由结果表生成，
  不用人工整理。
- 每个用例带「域」标签。报告按域汇总，一眼看出哪个功能面薄。
"""
from __future__ import annotations

import json
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Resp:
    """一次响应。字段直取，避免每处都写 `st, j, _, hd = call(...)`。"""

    __slots__ = ("status", "json", "headers", "body", "cookie")

    def __init__(self, status, body, headers):
        self.status = status
        self.headers = headers
        self.body = body
        self.cookie = ""
        for part in (headers.get("Set-Cookie") or "").split(";"):
            part = part.strip()
            if "=" in part and not part.lower().startswith(("path", "max-age",
                                                            "expires", "httponly",
                                                            "samesite", "secure")):
                self.cookie = part
                break
        try:
            self.json = json.loads(body.decode())
        except Exception:
            self.json = None

    @property
    def data(self):
        return (self.json or {}).get("data")

    @property
    def raw(self):
        """有些接口（/healthz）直接返回顶层对象，不包 data。"""
        return self.json or {}

    @property
    def msg(self):
        j = self.json or {}
        return str(j.get("msg") or j.get("detail") or "")

    @property
    def ctype(self):
        return (self.headers.get("Content-Type") or "") if self.headers else ""


class Client:
    """一个测试客户端：记住自己的会话 Cookie，链式调用。"""

    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.cookie = ""
        self._opener = urllib.request.build_opener(NoRedirect)

    # ---- 底层 ----
    def request(self, method, path, *, body=None, headers=None,
                cookie=None, raw=False, timeout=60):
        url = path if path.startswith("http") else self.base + path
        data = None
        h = dict(headers or {})
        if body is not None:
            if isinstance(body, bytes):
                data = body
            else:
                data = json.dumps(body).encode()
                h.setdefault("Content-Type", "application/json")
        ck = self.cookie if cookie is None else cookie
        if ck:
            h["Cookie"] = ck
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        try:
            with self._opener.open(req, timeout=timeout) as r:
                resp = Resp(r.status, r.read(), r.headers)
        except urllib.error.HTTPError as e:
            resp = Resp(e.code, e.read(), e.headers)
        except Exception as e:
            resp = Resp(0, str(e).encode(), {})
        if resp.cookie:
            self.cookie = resp.cookie
        return resp

    def get(self, p, **kw):
        return self.request("GET", p, **kw)

    # body 在 request() 里是 keyword-only（避免和 headers/cookie 混淆），
    # 这里必须用关键字传，不能按位置 —— 否则 TypeError。
    def post(self, p, body=None, **kw):
        return self.request("POST", p, body=body if body is not None else {}, **kw)

    def delete(self, p, **kw):
        return self.request("DELETE", p, **kw)

    def put(self, p, body=None, **kw):
        return self.request("PUT", p, body=body or {}, **kw)

    # ---- 登录态 ----
    def login(self, username, password):
        r = self.post("/api/login", {"username": username, "password": password})
        return r

    def anon(self):
        """全新客户端，不带任何 Cookie —— 测「未登录/无凭证」必须用它。

        踩过：直接复用已有 client 时，它会带着登录态或分享凭证，
        于是「无凭证应被拒」的断言永远失败（实际被放行了），
        看起来像产品漏洞，其实是测试自己在作弊。
        """
        return Client(self.base)

    def as_user(self, username, password):
        """复制一个带该用户会话的客户端。"""
        c = Client(self.base)
        c.login(username, password)
        return c

    # ---- 便捷 ----
    def upload(self, filename, content: bytes, family="", family_id="", batch="",
               tags="", kind="", ctype="application/octet-stream", path="/api/upload"):
        b = "----t" + str(int(time.time() * 1e6))
        body = (
            f"--{b}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="{filename}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n"
        ).encode() + content + (
            f"\r\n--{b}\r\n"
            f'Content-Disposition: form-data; name="family"\r\n\r\n{family}\r\n'
            f"--{b}\r\n"
            f'Content-Disposition: form-data; name="family_id"\r\n\r\n{family_id}\r\n'
            f"--{b}\r\n"
            f'Content-Disposition: form-data; name="batch"\r\n\r\n{batch}\r\n'
            f"--{b}\r\n"
            f'Content-Disposition: form-data; name="tags"\r\n\r\n{tags}\r\n'
            f"--{b}\r\n"
            f'Content-Disposition: form-data; name="kind"\r\n\r\n{kind}\r\n'
            f"--{b}--\r\n"
        ).encode()
        return self.request("POST", path, body=body,
                            headers={"Content-Type":
                                     f"multipart/form-data; boundary={b}"})

    def upload_id(self, filename, content: bytes, **kw):
        """上传并返回 doc_id（失败返回空串）。"""
        r = self.upload(filename, content, **kw)
        files = ((r.data or {}).get("files") or [{}])
        f0 = files[0] if files else {}
        return f0.get("id") or ""

    # ---- 专题 ----
    #
    # 专题现在是实体（families 表 + docs.family_id）。上传时只接受
    # **已存在**的 family_id —— 自由文本名字只有在同名专题存在时才能挂上。
    # 所以用例需要先建专题，两步走：fam_id() 建/取一个，再传给 upload。
    def fam_id(self, name, **kw):
        """建一个专题并返回 id（同名已存在则返回已有的）。"""
        r = self.post("/api/families", dict({"name": name}, **kw))
        if r.status == 200 and r.data:
            return r.data.get("id") or ""
        lst = self.get("/api/families")
        for f in ((lst.data or {}).get("items") or []):
            if f.get("name") == name:
                return f.get("id") or ""
        return ""


class Report:
    """结果收集 + 报告生成。"""

    def __init__(self):
        self.rows: list[dict] = []
        self.domain = ""
        self._t0 = time.time()
        self.domain_times: dict[str, float] = {}
        self._domain_start = time.time()

    def section(self, name):
        if self.domain:
            self.domain_times[self.domain] = time.time() - self._domain_start
        self.domain = name
        self._domain_start = time.time()
        print()
        print("─" * 78)
        print(f"▌ {name}")
        print("─" * 78)

    def _add(self, ok: bool, name: str, detail: str = "", ms: float = 0):
        self.rows.append({"domain": self.domain, "ok": ok,
                          "name": name, "detail": detail, "ms": ms})
        mark = "✓" if ok else "✗"
        line = f"  {mark} {name}"
        if detail and not ok:
            line += f"\n      → {detail}"
        print(line, flush=True)

    def ok(self, name, detail=""):
        self._add(True, name, detail)

    def bad(self, name, detail=""):
        self._add(False, name, detail)

    def check(self, cond, name, detail=""):
        """cond 为真记通过，否则记失败。返回 cond 便于链式判断。"""
        if cond:
            self.ok(name)
        else:
            self.bad(name, detail)
        return bool(cond)

    def eq(self, got, want, name):
        return self.check(got == want, name, f"期望 {want!r}，实际 {got!r}")

    def case(self, name):
        """装饰器：把一个函数当成用例，异常记为该用例失败。"""
        def deco(fn):
            t = time.time()
            try:
                fn()
                # 函数内部若没记任何断言，视为通过（纯流程用例）
                self.ok(name)
            except AssertionError as e:
                self.bad(name, str(e) or "断言失败")
            except Exception as e:
                self.bad(name, f"{type(e).__name__}: {e}\n"
                               + "".join(traceback.format_exc().splitlines(True)[-4:]))
            finally:
                _ = time.time() - t
            return fn
        return deco

    # ---- 汇总 ----
    @property
    def total(self):
        return len(self.rows)

    @property
    def passed(self):
        return sum(1 for r in self.rows if r["ok"])

    @property
    def failed(self):
        return [r for r in self.rows if not r["ok"]]

    def by_domain(self):
        out: dict[str, dict] = {}
        for r in self.rows:
            d = out.setdefault(r["domain"], {"ok": 0, "bad": 0, "cases": []})
            d["ok" if r["ok"] else "bad"] += 1
            d["cases"].append(r)
        return out

    def summary(self) -> str:
        dur = time.time() - self._t0
        lines = []
        lines.append("")
        lines.append("═" * 78)
        lines.append("测试报告")
        lines.append("═" * 78)
        lines.append(f"{'功能域':<26}{'通过':>6}{'失败':>6}{'合计':>6}{'耗时':>9}")
        lines.append("─" * 78)
        for name, d in self.by_domain().items():
            t = self.domain_times.get(name, 0)
            lines.append(f"{name:<26}{d['ok']:>6}{d['bad']:>6}"
                         f"{d['ok'] + d['bad']:>6}{t:>8.1f}s")
        lines.append("─" * 78)
        n_bad = len(self.failed)
        lines.append(f"{'合计':<26}{self.passed:>6}{n_bad:>6}{self.total:>6}{dur:>8.1f}s")
        lines.append("═" * 78)
        if n_bad:
            lines.append("")
            lines.append(f"失败明细（{n_bad} 项）：")
            for r in self.failed:
                lines.append(f"  [{r['domain']}] {r['name']}")
                if r["detail"]:
                    for ln in str(r["detail"]).splitlines()[:6]:
                        lines.append(f"      {ln}")
        else:
            lines.append("")
            lines.append("全部通过。")
        lines.append("")
        return "\n".join(lines)