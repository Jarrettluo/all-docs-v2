#!/usr/bin/env bash
# 全文档 v2 · 启动脚本
#
# 两种用法都能跑：
#   宿主机：  ./run.sh                      （数据默认落在仓库同级 data/）
#   容器：    CMD ["./run.sh"]              （VAULT_DATA=/data 由镜像 ENV 给）
#
# 注意：生产环境的 systemd 单元直接 exec uvicorn，不走这个脚本，
# 所以这里的默认值修改不影响线上。
set -euo pipefail
cd "$(dirname "$0")"

# 仓库自己的 data/ 作为默认值，避免硬编码某台机器的绝对路径
_REPO_DIR="$(pwd)"
export VAULT_DATA="${VAULT_DATA:-${_REPO_DIR}/data}"
export VAULT_PREFIX="${VAULT_PREFIX:-}"
export PYTHONPATH="${PYTHONPATH:-${_REPO_DIR}}"

# 容器里必须监听 0.0.0.0，否则宿主机进不来；本机默认只听回环更安全
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-7020}"

exec python3 -m uvicorn app.main:app \
  --host "$HOST" --port "$PORT" --workers 1 \
  --proxy-headers --forwarded-allow-ips='*'