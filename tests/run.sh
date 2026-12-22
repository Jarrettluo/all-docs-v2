#!/usr/bin/env bash
# 起一个隔离的测试环境（独立库 + 独立桶 + 独立端口 + 独立缓存），跑回归测试。
#
# 为什么必须隔离：生产库里有真实文档（钱学森著作、公司专利、股票日报）。
# 直接对着生产跑回归会污染数据，也会让测试结果不可信。
#
# 用法：
#   bash tests/run.sh            # 起环境 → 跑测试 → 清理
#   KEEP=1 bash tests/run.sh     # 跑完保留环境（调试用，端口会打出来）
set -uo pipefail

SRC=/home/ubuntu/github/all-docs-v2
PORT="${PORT:-7045}"
DB="${DB:-alldocs_test}"
BUCKET="${BUCKET:-alldocs-test}"
WORK="${WORK:-/tmp/alldocs-test-run}"
PG_CONTAINER="${PG_CONTAINER:-alldocs-pg}"

cleanup() {
  if [ "${KEEP:-0}" = "1" ]; then
    echo "[run] KEEP=1，保留环境：http://127.0.0.1:$PORT  库=$DB  桶=$BUCKET  目录=$WORK"
    return
  fi
  echo "[run] 清理…"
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
                  region_name="us-east-1", config=Config(s3={"addressing_style": "path"}))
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
  echo "[run] 清理完成"
}
trap cleanup EXIT

echo "[run] 准备库 $DB 与桶 $BUCKET"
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
                  region_name="us-east-1", config=Config(s3={"addressing_style": "path"}))
try:
    s3.create_bucket(Bucket=sys.argv[1])
except Exception:
    pass
PY

# 从生产 .env 取连接串，只换库名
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
export SESSION_SECRET='test-secret-only-for-regression'
export AGENT_KEY_PATH=$WORK/data/agent_key.txt
export ADMIN_PASSWORD_HASH=''
export ALLOW_REGISTER=1
export APP_TZ=Asia/Shanghai
export PYTHONPATH=$SRC
exec python3 -m uvicorn app.main:app --host 127.0.0.1 --port $PORT --workers 1
EOF
chmod +x "$WORK/run.sh"

echo "[run] 启动服务 :$PORT"
setsid nohup "$WORK/run.sh" > "$WORK/server.log" 2>&1 < /dev/null &

for i in $(seq 1 40); do
  if curl -s -o /dev/null --max-time 1 "http://127.0.0.1:$PORT/healthz"; then
    echo "[run] 服务就绪"
    break
  fi
  sleep 0.5
done

if ! curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$PORT/healthz"; then
  echo "[run] 服务启动失败，日志："
  tail -20 "$WORK/server.log"
  exit 1
fi

TEST_BASE="http://127.0.0.1:$PORT" python3 "$SRC/tests/test_core.py"
RC=$?
echo "[run] 测试退出码 $RC"
exit $RC