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

REPORT="${REPORT:-$SRC/tests/report.json}"
TEST_BASE="http://127.0.0.1:$PORT" python3 "$SRC/tests/run_all.py" --json "$REPORT"
RC=$?

if [ "$RC" -ne 0 ] && [ -f "$WORK/server.log" ]; then
  echo
  echo "[lab] 服务端异常（若有）："
  grep -iE "traceback|error|exception" "$WORK/server.log" | tail -12 || true
fi

echo "[lab] 退出码 $RC"
exit $RC