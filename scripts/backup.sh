#!/usr/bin/env bash
# all-docs-v2 每日备份
#
# 备份内容：
#   1. PostgreSQL（文档元数据、页面文本、用户、审计、令牌）—— 权威数据
#   2. MinIO 桶清单（只记清单，不备份原始文件：原件在 MinIO 有副本，
#      且体积大，靠对象存储自身冗余；清单用于核对「库记录的文件是否还在」）
#
# 设计要点（照抄 city-loop 踩过的坑）：
#  - 自定义格式 -Fc，支持 pg_restore 选择性恢复
#  - 备份后做完整性校验：能 pg_restore --list 且含核心表
#    这是防「文件生成了但内容是空的」这类最危险的假成功
#  - 保留 14 天
#  - 任何一步失败非 0 退出，写 journal，供 healthcheck 发现
#
# ⚠️ 不要写 `pg_restore ... | grep -q`：grep -q 命中即退出，
#    上游收到 SIGPIPE(141)，pipefail 下整条管道判失败 → 校验永远不通过。
set -uo pipefail

BACKUP_DIR="${BACKUP_DIR:-/home/ubuntu/backups/all-docs-v2}"
KEEP_DAYS="${KEEP_DAYS:-14}"
ENV_FILE=/home/ubuntu/github/all-docs-v2/.env
CONTAINER="${CONTAINER:-alldocs-pg}"
DB="${DB:-alldocs}"
DBUSER="${DBUSER:-alldocs}"
STAMP=$(date +%Y%m%d-%H%M%S)
LOG_TAG=alldocs-backup

mkdir -p "$BACKUP_DIR"

log() { echo "[$(date -Is)] $*"; logger -t "$LOG_TAG" "$*"; }

# ── 1. PostgreSQL 备份 ─────────────────────────────────────
PG_FILE="$BACKUP_DIR/pg-$STAMP.dump"
log "开始备份 PostgreSQL → $PG_FILE"

if ! docker exec "$CONTAINER" pg_dump -U "$DBUSER" -d "$DB" -Fc \
      > "$PG_FILE" 2>/tmp/alldocs-pgdump.err; then
  log "ERROR: pg_dump 失败: $(head -3 /tmp/alldocs-pgdump.err)"
  rm -f "$PG_FILE"
  exit 1
fi

# 空文件检查：pg_dump 有时会「成功」但写出 0 字节（连接中途断开）
if [ ! -s "$PG_FILE" ]; then
  log "ERROR: 备份文件是空的"
  rm -f "$PG_FILE"
  exit 1
fi

# 完整性校验：能被 pg_restore 列出，且含核心表数据
TOC=$(mktemp)
if ! docker exec -i "$CONTAINER" pg_restore --list < "$PG_FILE" > "$TOC" 2>/dev/null; then
  log "ERROR: 备份无法解析（pg_restore --list 失败）"
  rm -f "$PG_FILE" "$TOC"
  exit 1
fi

# 核心表必须都在（缺一个说明备份不完整）
for t in docs pages chunks users collections shares; do
  if ! grep -q "TABLE DATA public $t" "$TOC"; then
    log "ERROR: 备份校验失败（缺 $t 表数据）"
    rm -f "$PG_FILE" "$TOC"
    exit 1
  fi
done
rm -f "$TOC"

# 记录文档数，便于恢复后核对
DOC_COUNT=$(docker exec "$CONTAINER" psql -U "$DBUSER" -d "$DB" -tAc \
  "SELECT COUNT(*) FROM docs" 2>/dev/null || echo "?")
PG_SIZE=$(du -h "$PG_FILE" | cut -f1)
log "PostgreSQL 备份完成 ($PG_SIZE, $DOC_COUNT 份文档)"

# ── 2. MinIO 清单 ──────────────────────────────────────────
# 不备份原始文件：几十 GB，且对象存储自身有冗余。
# 记清单是为了核对「库里记录的文件在对象存储里是否都还在」。
LIST_FILE="$BACKUP_DIR/objects-$STAMP.txt"
log "记录对象存储清单 → $LIST_FILE"
# mc 镜像命令在容器里不一定有，改用 python + boto3（和 app 用同一套配置）
if python3 - "$LIST_FILE" <<'PYEOF' 2>/tmp/alldocs-list.err
import os, sys
sys.path.insert(0, "/home/ubuntu/github/all-docs-v2")
from dotenv import load_dotenv
load_dotenv("/home/ubuntu/github/all-docs-v2/.env")
import boto3
from botocore.client import Config
s3 = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"],
                  aws_access_key_id=os.environ["S3_ACCESS_KEY"],
                  aws_secret_access_key=os.environ["S3_SECRET_KEY"],
                  region_name=os.environ.get("S3_REGION", "us-east-1"),
                  config=Config(s3={"addressing_style": "path"}))
bucket = os.environ.get("STORAGE_BUCKET", "all-docs")
n = 0
tok = None
with open(sys.argv[1], "w", encoding="utf-8") as f:
    while True:
        kw = {"Bucket": bucket, "MaxKeys": 1000}
        if tok:
            kw["ContinuationToken"] = tok
        r = s3.list_objects_v2(**kw)
        for o in r.get("Contents", []):
            f.write(f"{o['Key']}\t{o['Size']}\t{o['LastModified'].isoformat()}\n")
            n += 1
        if not r.get("IsTruncated"):
            break
        tok = r.get("NextContinuationToken")
print(f"{n} objects")
PYEOF
then
  OBJ_COUNT=$(tail -1 /tmp/alldocs-list.err 2>/dev/null || echo "?")
  log "对象存储清单完成（$(wc -l < "$LIST_FILE" 2>/dev/null || echo 0) 条）"
else
  log "WARN: 对象清单获取失败（不影响数据库备份）: $(head -2 /tmp/alldocs-list.err)"
  rm -f "$LIST_FILE"
fi

# ── 3. 清理过期备份 ────────────────────────────────────────
DELETED=$(find "$BACKUP_DIR" -maxdepth 1 -type f \
  \( -name 'pg-*.dump' -o -name 'objects-*.txt' \) \
  -mtime +"$KEEP_DAYS" -print -delete 2>/dev/null | wc -l)
[ "$DELETED" -gt 0 ] && log "清理了 $DELETED 个超过 ${KEEP_DAYS} 天的旧备份"

TOTAL=$(du -sh "$BACKUP_DIR" 2>/dev/null | cut -f1)
COUNT=$(find "$BACKUP_DIR" -maxdepth 1 -type f 2>/dev/null | wc -l)
log "完成：共 $COUNT 个文件，占用 $TOTAL"