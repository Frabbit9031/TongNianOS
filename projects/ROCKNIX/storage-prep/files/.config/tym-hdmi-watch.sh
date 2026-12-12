#!/bin/sh
# HDMI 热插拔监控：任意门是 KMSDRM 直出，插上/拔掉电视后需要重启前端重新枚举输出。
# 由 autostart/r50x-setup.sh 用 sh 启动，不依赖文件执行位。
LOG=/storage/.config/tym-hdmi.log
STATUS=/storage/.config/r50x-frontend/data/status.json
READY=/storage/.config/r50x-frontend/data/boot-ready.json

[ -f "$LOG" ] || : >"$LOG"

log() { echo "$(date '+%F %T') $*" >>"$LOG"; }

hdmi_status() {
  state="$(cat /run/hdmi-status.last 2>/dev/null)"
  [ -n "$state" ] || state="$(cat /sys/class/drm/card*-HDMI-A-*/status 2>/dev/null | head -n1)"
  echo "$state"
}

# 单实例：没有 --daemon 时负责把自己放到后台。
if [ "$1" != "--daemon" ]; then
  if pgrep -f 'tym-hdmi-watch\.sh --daemon' >/dev/null 2>&1; then
    exit 0
  fi
  if command -v setsid >/dev/null 2>&1; then
    setsid /bin/sh "$0" --daemon >/dev/null 2>&1 &
  else
    ( trap '' HUP; exec /bin/sh "$0" --daemon ) >/dev/null 2>&1 &
  fi
  exit 0
fi

STATE=""
ATTEMPT=0
LAST_TRY=0
log "watch started"

while true; do
  sleep 2
  CURRENT="$(hdmi_status)"
  [ -n "$CURRENT" ] || continue

  if [ "$CURRENT" != "$STATE" ]; then
    if [ -n "$STATE" ]; then
      log "hdmi $STATE -> $CURRENT"
      /usr/lib/autostart/quirks/bin/hdmi-speaker >/dev/null 2>&1 || true
      /bin/sh /storage/.config/tym-audio-fix.sh >/dev/null 2>&1 || true
    fi
    STATE="$CURRENT"
    ATTEMPT=0
  fi

  # 前端还没就绪时不动作，避免开机阶段误重启。
  [ -f "$READY" ] || continue
  /usr/bin/systemctl is-active --quiet r50x-frontend.service || continue

  # 游戏运行中不重启；游戏退出后 resume 会按当前显示重新初始化。
  if grep -q '"stage": "launching"' "$STATUS" 2>/dev/null; then
    continue
  fi

  if [ "$CURRENT" = "connected" ]; then
    ENABLED="$(cat /sys/class/drm/card*-HDMI-A-*/enabled 2>/dev/null | head -n1)"
    TARGET="HDMI"
  else
    ENABLED="$(cat /sys/class/drm/card*-DSI-*/enabled 2>/dev/null | head -n1)"
    TARGET="DSI"
  fi
  [ -n "$ENABLED" ] || continue
  [ "$ENABLED" = "enabled" ] && continue
  [ "$ATTEMPT" -ge 2 ] && continue

  NOW="$(date +%s)"
  [ $((NOW - LAST_TRY)) -lt 8 ] && continue
  LAST_TRY="$NOW"
  ATTEMPT=$((ATTEMPT + 1))
  log "restart #$ATTEMPT for $TARGET (hdmi=$CURRENT enabled=$ENABLED)"
  /usr/bin/systemctl restart r50x-frontend.service
done
