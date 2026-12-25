#!/usr/bin/env python3
"""全功能自测：跑全部用例集，输出测试报告。

用法：
    python3 tests/run_all.py                    # 跑默认地址 http://127.0.0.1:7045
    TEST_BASE=http://127.0.0.1:7020 python3 tests/run_all.py
    python3 tests/run_all.py --json report.json # 同时导出 JSON

前置：一个干净实例（用 tests/lab.sh 起）。脚本会自己注册管理员与普通用户，
所以必须跑在空库上 —— 跑到有数据的库上会因为用户名已存在而失败。

为什么必须空库：用例之间有因果（上传→检索→分享→删除），
复用生产库会让断言互相污染，且可能删掉真实文档。
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from harness import Client, Report  # noqa: E402

SUITES = [
    ("认证与用户", "test_auth_users"),
    ("文档与解析", "test_docs"),
    ("全文检索", "test_search"),
    ("分享链接", "test_share"),
    ("回收站与版本", "test_lifecycle"),
    ("管理与智能体", "test_admin_agent"),
    ("热榜与导航", "test_hot"),
    ("定时任务", "test_sched"),
]


def main() -> int:
    base = os.environ.get("TEST_BASE", "http://127.0.0.1:7045").rstrip("/")
    json_out = ""
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--json" and i + 1 < len(args):
            json_out = args[i + 1]

    print("=" * 78)
    print("全文档 v2 · 全功能自测")
    print("=" * 78)
    print(f"目标：{base}")
    print(f"时间：{time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"用例集：{len(SUITES)} 个")

    # 连通性预检：目标没起来就别跑一堆超时
    probe = Client(base)
    r = probe.get("/healthz", timeout=10)
    if r.status != 200:
        print(f"\n[致命] 目标不可达（/healthz 返回 {r.status}）。"
              f"请先起实例：bash tests/lab.sh")
        return 2
    docs = (r.data or {}).get("docs")
    if docs:
        print(f"\n[注意] 目标库里有 {docs} 份文档 —— 用例假定空库，"
              f"用户名冲突或断言污染可能导致误报。建议用 tests/lab.sh 起干净实例。")

    R = Report()
    c = Client(base)
    ctx: dict = {}

    for label, mod_name in SUITES:
        try:
            mod = __import__(f"suites.{mod_name}", fromlist=["run"])
        except Exception as e:
            R.section(label)
            R.bad(f"加载用例集 {mod_name}", f"{type(e).__name__}: {e}")
            continue
        try:
            out = mod.run(c, R, ctx)
            if isinstance(out, dict):
                ctx.update(out)
        except Exception as e:
            R.section(label)
            R.bad(f"用例集 {mod_name} 崩溃",
                  f"{type(e).__name__}: {e}\n"
                  + "".join(traceback.format_exc().splitlines(True)[-6:]))

    report = R.summary()
    print(report)

    if json_out:
        Path(json_out).write_text(json.dumps({
            "base": base,
            "when": time.strftime("%Y-%m-%d %H:%M:%S"),
            "total": R.total,
            "passed": R.passed,
            "failed": len(R.failed),
            "domains": {k: {"ok": v["ok"], "bad": v["bad"]}
                        for k, v in R.by_domain().items()},
            "failures": [{"domain": x["domain"], "name": x["name"],
                          "detail": x["detail"]} for x in R.failed],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON 报告：{json_out}")

    return 1 if R.failed else 0


if __name__ == "__main__":
    sys.exit(main())