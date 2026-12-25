#!/usr/bin/env bash
# 测试实验室：起一个完全隔离的实例跑全功能自测，跑完清理。
#
# 为什么必须隔离：用例假定空库（会注册固定用户名、上传测试文档、
# 删除文档）。对着生产库跑既会污染数据，也会因为用户名冲突误报。
#
# 用法：
#   bash tests/lab.sh              # 起环境 → 跑全部用例 → 清理
#   KEEP=1 bash tests/lab.sh       # 跑完保留环境（调试用，会打印端口）
#   PORT=7055 bash tests/lab.sh    # 换端口
set -uo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${PORT:-7055}"
DB="${DB:-alldocs_lab}"
BUCKET="${BUCKET:-alldocs-lab}"
WORK="${WORK:-/tmp/alldocs-lab}"
PG_CONTAINER="${PG_CONTAINER:-alldocs-pg}"

cleanup() {
  if [ "${KEEP:-0}" = "1" ]; then
    echo "[lab] KEEP=1，保留环境"
    echo "       地址 http://127.0.0.1:$PORT"
    echo "       库   $DB    桶 $BUCKET"
    echo "       目录 $WORK"
    return
  fi
  echo "[lab] 清理…"
  local pid
  pid=$(ss -tlnp 2>/dev/null | grep ":$PORT " | grep -oP 'pid=\K[0-9]+' | head -1)
  [ -n "$pid" ] && kill "$pid" 2>/dev/null
  sleep 1
  docker exec "$PG_CONTAINER" psql -U alldocs -d postgres \
    -c "DROP DATABASE IF EXISTS $DB;" >/dev/null 2>&1
  python3 - "$BUCKET" <<'PY' 2>/dev/null
import os, sys
sys.path.insert(0, "/home/ubuntu/github/all-docs-v2")
from dotenv import load_dotenv
load_dotenv("/home/ubuntu/github/all-docs-v2/.env")
import boto3
from botocore.client import Config
s3 = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"],
                  aws_access_key_id=os.environ["S3_ACCESS_KEY"],
                  aws_secret_access_key=os.environ["S3_SECRET_KEY"],
                  region_name="us-east-1",
                  config=Config(s3={"addressing_style": "path"}))
b = sys.argv[1]
try:
    while True:
        objs = s3.list_objects_v2(Bucket=b).get("Contents", [])
        if not objs:
            break
        for o in objs:
            s3.delete_object(Bucket=b, Key=o["Key"])
    s3.delete_bucket(Bucket=b)
except Exception:
    pass
PY
  rm -rf "$WORK"
  echo "[lab] 清理完成"
}
trap cleanup EXIT

echo "[lab] 准备隔离环境"
docker exec "$PG_CONTAINER" psql -U alldocs -d postgres \
  -c "DROP DATABASE IF EXISTS $DB;" >/dev/null 2>&1
docker exec "$PG_CONTAINER" createdb -U alldocs "$DB" || exit 1
docker exec "$PG_CONTAINER" psql -U alldocs -d "$DB" \
  -c "create extension if not exists pg_trgm; create extension if not exists pgcrypto;" \
  >/dev/null 2>&1

mkdir -p "$WORK"/{cache/files,cache/preview,cache/thumbs,data}

python3 - "$BUCKET" <<'PY' || exit 1
import os, sys
sys.path.insert(0, "/home/ubuntu/github/all-docs-v2")
from dotenv import load_dotenv
load_dotenv("/home/ubuntu/github/all-docs-v2/.env")
import boto3
from botocore.client import Config
s3 = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"],
                  aws_access_key_id=os.environ["S3_ACCESS_KEY"],
                  aws_secret_access_key=os.environ["S3_SECRET_KEY"],
                  region_name="us-east-1",
                  config=Config(s3={"addressing_style": "path"}))
try:
    s3.create_bucket(Bucket=sys.argv[1])
except Exception:
    pass
PY

DBURL=$(grep '^DATABASE_URL=' "$SRC/.env" | cut -d= -f2- | sed "s#/[^/]*\$#/$DB#")
cat > "$WORK/run.sh" <<EOF
#!/usr/bin/env bash
set -euo pipefail
cd $SRC
export DATABASE_URL='$DBURL'
export STORAGE_BUCKET='$BUCKET'
export S3_ENDPOINT='$(grep '^S3_ENDPOINT=' "$SRC/.env" | cut -d= -f2-)'
export S3_ACCESS_KEY='$(grep '^S3_ACCESS_KEY=' "$SRC/.env" | cut -d= -f2-)'
export S3_SECRET_KEY='$(grep '^S3_SECRET_KEY=' "$SRC/.env" | cut -d= -f2-)'
export STORAGE_BACKEND=minio
export S3_REGION=us-east-1
export S3_PATH_STYLE=true
export VAULT_CACHE=$WORK/cache
export SESSION_SECRET='lab-secret-do-not-use-in-prod'
export AGENT_KEY_PATH=$WORK/data/agent_key.txt
export ADMIN_PASSWORD_HASH=''
export ALLOW_REGISTER=1
export APP_TZ=Asia/Shanghai
# 热榜的 60 秒结果缓存关掉：用例里「刚读一份文档，立刻查 24 小时榜」
# 必须立刻看到自己那条，缓存开着会时好时坏（生产不受影响）。
export HOT_CACHE_TTL=0
export PYTHONPATH=$SRC
exec python3 -m uvicorn app.main:app --host 127.0.0.1 --port $PORT --workers 1
EOF
chmod +x "$WORK/run.sh"

echo "[lab] 启动 :$PORT"
setsid nohup "$WORK/run.sh" > "$WORK/server.log" 2>&1 < /dev/null &

for _ in $(seq 1 40); do
  if curl -s -o /dev/null --max-time 1 "http://127.0.0.1:$PORT/healthz"; then break; fi
  sleep 0.5
done
if ! curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$PORT/healthz"; then
  echo "[lab] 启动失败，日志："
  tail -25 "$WORK/server.log"
  exit 1
fi
echo "[lab] 就绪"

# ---------- 1) 接口层 ----------
REPORT="${REPORT:-$SRC/tests/report.json}"
TEST_BASE="http://127.0.0.1:$PORT" python3 "$SRC/tests/run_all.py" --json "$REPORT"
RC_API=$?

# ---------- 2) UI 层 ----------
#
# 为什么要分成两层跑：接口层证明「后端逻辑对」，UI 层证明「人点得动」。
# 选择器改坏、事件没绑上、CSS 把按钮盖住、手机端尺寸不对 —— 这些
# 接口测试全绿也发现不了。2026-12-22 的「合集加文档 422」接口层能抓，
# 但「详情抽屉打不开」「按钮点不动」只能靠这一层。
UI_RC=0
if [ "${SKIP_UI:-0}" = "1" ]; then
  echo
  echo "[lab] SKIP_UI=1，跳过 UI 测试"
else
  # UI 用例需要干净库：它会自己注册管理员并播种文档。
  # 接口测试已经把库写满了（用户/文档/分享都占用了固定名字），
  # 所以这里必须换一个全新的库，否则用户名冲突直接挂。
  echo
  echo "[lab] 准备 UI 测试专用环境"
  UI_DB="${DB}_ui"
  UI_BUCKET="${BUCKET}-ui"
  UI_WORK="${WORK}-ui"
  UI_PORT=$((PORT + 1))

  docker exec "$PG_CONTAINER" psql -U alldocs -d postgres \
    -c "DROP DATABASE IF EXISTS $UI_DB;" >/dev/null 2>&1
  docker exec "$PG_CONTAINER" createdb -U alldocs "$UI_DB" || exit 1
  docker exec "$PG_CONTAINER" psql -U alldocs -d "$UI_DB" \
    -c "create extension if not exists pg_trgm; create extension if not exists pgcrypto;" \
    >/dev/null 2>&1
  mkdir -p "$UI_WORK"/{cache/files,cache/preview,cache/thumbs,data}

  python3 - "$UI_BUCKET" <<'PYB'
import os, sys
sys.path.insert(0, "/home/ubuntu/github/all-docs-v2")
from dotenv import load_dotenv
load_dotenv("/home/ubuntu/github/all-docs-v2/.env")
import boto3
from botocore.client import Config
s3 = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"],
                  aws_access_key_id=os.environ["S3_ACCESS_KEY"],
                  aws_secret_access_key=os.environ["S3_SECRET_KEY"],
                  region_name="us-east-1",
                  config=Config(s3={"addressing_style": "path"}))
try:
    s3.create_bucket(Bucket=sys.argv[1])
except Exception:
    pass
PYB

  UI_DBURL=$(echo "$DBURL" | sed "s#/[^/]*\$#/$UI_DB#")
  cat > "$UI_WORK/run.sh" <<EOF2
#!/usr/bin/env bash
set -euo pipefail
cd $SRC
export DATABASE_URL='$UI_DBURL'
export STORAGE_BUCKET='$UI_BUCKET'
export S3_ENDPOINT='$(grep '^S3_ENDPOINT=' "$SRC/.env" | cut -d= -f2-)'
export S3_ACCESS_KEY='$(grep '^S3_ACCESS_KEY=' "$SRC/.env" | cut -d= -f2-)'
export S3_SECRET_KEY='$(grep '^S3_SECRET_KEY=' "$SRC/.env" | cut -d= -f2-)'
export STORAGE_BACKEND=minio
export S3_REGION=us-east-1
export S3_PATH_STYLE=true
export VAULT_CACHE=$UI_WORK/cache
export SESSION_SECRET='ui-se…prod'
export AGENT_KEY_PATH=$UI_WORK/data/agent_key.txt
export ADMIN_PASSWORD_HASH=''
export ALLOW_REGISTER=1
export APP_TZ=Asia/Shanghai
export HOT_CACHE_TTL=0
export PYTHONPATH=$SRC
exec python3 -m uvicorn app.main:app --host 127.0.0.1 --port $UI_PORT --workers 1
EOF2
  chmod +x "$UI_WORK/run.sh"
  setsid nohup "$UI_WORK/run.sh" > "$UI_WORK/server.log" 2>&1 < /dev/null &
  for _ in $(seq 1 40); do
    if curl -s -o /dev/null --max-time 1 "http://127.0.0.1:$UI_PORT/healthz"; then break; fi
    sleep 0.5
  done

  if curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$UI_PORT/healthz"; then
    SHOT_DIR="${SHOT_DIR:-/tmp/ui-shots}" \
    BASE="http://127.0.0.1:$UI_PORT" \
    JSON="$SRC/tests/ui-report.json" \
      node "$SRC/tests/ui/run_ui.js"
    UI_RC=$?
  else
    echo "[lab] UI 环境启动失败"
    tail -20 "$UI_WORK/server.log"
    UI_RC=1
  fi

  # 清理 UI 环境
  UI_PID=$(ss -tlnp 2>/dev/null | grep ":$UI_PORT " | grep -oP 'pid=\K[0-9]+' | head -1)
  [ -n "$UI_PID" ] && kill "$UI_PID" 2>/dev/null
  docker exec "$PG_CONTAINER" psql -U alldocs -d postgres \
    -c "DROP DATABASE IF EXISTS $UI_DB;" >/dev/null 2>&1
  rm -rf "$UI_WORK"
fi

RC=$RC_API
[ "$UI_RC" -ne 0 ] && RC=$UI_RC

if [ "$RC" -ne 0 ] && [ -f "$WORK/server.log" ]; then
  echo
  echo "[lab] 服务端异常（若有）："
  grep -iE "traceback|error|exception" "$WORK/server.log" | tail -12 || true
fi

echo "[lab] 退出码 $RC"
exit $RC