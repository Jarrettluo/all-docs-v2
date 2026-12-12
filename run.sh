#!/usr/bin/env bash
# 全文档 v2 · 启动脚本
set -euo pipefail
cd "$(dirname "$0")"

export VAULT_DATA="${VAULT_DATA:-/home/ubuntu/all-docs-v2/data}"
export VAULT_PREFIX="${VAULT_PREFIX:-}"
export PYTHONPATH="$(pwd)"

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-7020}"

exec python3 -m uvicorn app.main:app --host "$HOST" --port "$PORT" --workers 1 --proxy-headers --forwarded-allow-ips='*'