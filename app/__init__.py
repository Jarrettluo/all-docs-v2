"""全文档 v2 · 应用包初始化：加载 .env 后再导入各模块。"""
from __future__ import annotations

import os
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent


def load_env() -> None:
    """加载仓库根目录的 .env（不覆盖已存在的环境变量）。"""
    env_file = _BASE / ".env"
    if env_file.exists():
        try:
            from dotenv import load_dotenv
            load_dotenv(env_file, override=False)
            return
        except ImportError:
            pass
    # 无 python-dotenv 时的兜底解析
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


load_env()

BASE_DIR = str(_BASE)