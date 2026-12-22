#!/usr/bin/env bash
# all-docs-v2 健康巡检（供 systemd timer 每 5 分钟执行）
#
# 检查项：
#   1. /healthz 里的 DB 与对象存储是否都 true
#   2. systemd 关键单元是否 active（服务本身 + 备份/巡检 timer）
#   3. 上次备份是否失败过（oneshot 失败后停在 failed，等下次成功才清）
#   4. 磁盘余量
#   5. 备份新鲜度（26 小时内必须有新备份 —— 能发现「定时器静默失效」）
#   6. 缓存目录是否失控增长
#
# 只在异常时输出 + 记 journal（正常静默，避免刷屏）。
set -uo pipefail

API=http://127.0.0.1:7020/healthz
LOG_TAG=alldocs-health
ALERT=0
BACKUP_DIR=/home/ubuntu/backups/all-docs-v2
CACHE_DIR=/home/ubuntu/all-docs-v2/cache

fail() {
  ALERT=1
  logger -t "$LOG_TAG" "ALERT: $1"
  echo "[$(date -Is)] ALERT: $1"
}

# ── 1. 依赖健康 ────────────────────────────────────────────
H=$(curl -s --max-time 8 "$API" 2>/dev/null)
if [ -z "$H" ]; then
  fail "healthz 无响应（服务可能已挂）"
else
  # healthz 返回的是嵌套结构：{"db":{"ok":true,...},"storage":{"ok":true,...}}
  # 一开始按布尔值读，导致每一项都判成异常（运维最怕假告警，会让人忽略真告警）
  for k in db storage; do
    v=$(echo "$H" | python3 -c "
import sys, json
d = json.load(sys.stdin).get('$k') or {}
print('True' if d.get('ok') else 'False')" 2>/dev/null)
    [ "$v" = "True" ] || fail "依赖异常: $k=$v"
  done
fi

# ── 2. systemd 单元 ────────────────────────────────────────
for u in alldocs-v2 alldocs-backup.timer alldocs-health.timer; do
  st=$(systemctl is-active "$u" 2>/dev/null)
  [ "$st" = "active" ] || fail "单元异常: $u=$st"
done

# ── 3. 上次备份是否失败 ────────────────────────────────────
if [ "$(systemctl is-failed alldocs-backup 2>/dev/null)" = "failed" ]; then
  fail "上次备份执行失败（alldocs-backup 处于 failed，日志见 /var/log/alldocs-backup.log）"
fi

# ── 4. 磁盘 ────────────────────────────────────────────────
USE=$(df / | awk 'NR==2 {gsub("%","",$5); print $5}')
if [ "${USE:-0}" -ge 90 ]; then
  fail "磁盘使用率 ${USE}%（≥90%）"
fi

# ── 5. 备份新鲜度（最多 26 小时，留 2 小时容差）────────────
LATEST=$(find "$BACKUP_DIR" -maxdepth 1 -name 'pg-*.dump' -mmin -1560 2>/dev/null | head -1)
[ -n "$LATEST" ] || fail "26 小时内没有新的数据库备份（备份定时器可能失效）"

# ── 6. 缓存目录失控 ────────────────────────────────────────
# 超 5GB 说明清理没生效（正常应在 1GB 内）
if [ -d "$CACHE_DIR" ]; then
  CACHE_MB=$(du -sm "$CACHE_DIR" 2>/dev/null | cut -f1)
  if [ "${CACHE_MB:-0}" -ge 5120 ]; then
    fail "缓存目录 ${CACHE_MB}MB（≥5GB，清理可能失效）"
  fi
fi

[ "$ALERT" -eq 0 ] && exit 0
exit 1