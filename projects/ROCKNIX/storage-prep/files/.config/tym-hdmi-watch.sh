#!/bin/sh
# HDMI 热插拔监控：任意门是 KMSDRM 直出，插上/拔掉电视后需要重启前端重新枚举输出。
# 由 autostart/r50x-setup.sh 用 sh 启动，不依赖文件执行位。
#
# 除显示切换外，本机还需要处理两件事：
# 1. 音频：rk628 的 HDMI 声卡在驱动层存在，但 WirePlumber 在 HDMI 热插入后不会
#    自动新建对应 sink，导致电视无声。插入时重建音频设备并把默认输出切到 HDMI；
#    拔出时恢复喇叭（Playback Path=SPK）并切回内置声卡。
# 2. 内屏：HDMI 拔出后内核会把 DSI 连接器标成 disconnected，前端即使重启也不会
#    重新点亮内屏，表现为黑屏但有声音。这里强制把 DSI 连接器置回 connected。
LOG=/storage/.config/tym-hdmi.log
STATUS=/storage/.config/r50x-frontend/data/status.json
READY=/storage/.config/r50x-frontend/data/boot-ready.json

[ -f "$LOG" ] || : >"$LOG"

# pactl 依赖 XDG_RUNTIME_DIR，必须和普通会话保持一致。
# 注意：/etc/profile 自带同名 log()，这里必须用独立名字，否则日志会被写到 syslog。
. /etc/profile 2>/dev/null || true

hlog() { echo "$(date '+%F %T') $*" >>"$LOG"; }

DSI_STATUS=$(ls /sys/class/drm/card*-DSI-*/status 2>/dev/null | head -n1)
HDMI_STATUS=$(ls /sys/class/drm/card*-HDMI-A-*/status 2>/dev/null | head -n1)

hdmi_status() {
  state=""
  [ -n "$HDMI_STATUS" ] && state="$(cat "$HDMI_STATUS" 2>/dev/null)"
  [ -n "$state" ] || state="$(cat /run/hdmi-status.last 2>/dev/null)"
  echo "$state"
}

hdmi_sink_name() {
  pactl list short sinks 2>/dev/null | awk '/rk628/ {print $2; exit}'
}

spk_sink_name() {
  pactl list short sinks 2>/dev/null | awk '/rk817/ {print $2; exit}'
}

set_playback_path() {
  amixer -c "${ALSA_PRIMARY_CARD:-0}" -q cset name="Playback Path" "$1" >/dev/null 2>&1 || true
}

audio_hdmi() {
  if [ -z "$(hdmi_sink_name)" ]; then
    hlog "hdmi sink missing, restart wireplumber"
    /usr/bin/systemctl restart wireplumber >/dev/null 2>&1 || true
    sleep 3
  fi
  sink="$(hdmi_sink_name)"
  if [ -n "$sink" ]; then
    pactl set-default-sink "$sink" >/dev/null 2>&1 || true
    hlog "audio -> hdmi ($sink)"
  else
    # HDMI 声卡仍不可用：至少别把喇叭留在静音状态。
    set_playback_path SPK
    hlog "hdmi sink still missing, speaker restored"
  fi
}

audio_internal() {
  set_playback_path SPK
  sink="$(spk_sink_name)"
  [ -n "$sink" ] && pactl set-default-sink "$sink" >/dev/null 2>&1 || true
  hlog "audio -> internal"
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
PENDING=0
PENDING_AT=0
ATTEMPT=0
STABLE_AT=0
LAST_TRY=0
hlog "watch started"

while true; do
  sleep 2
  CURRENT="$(hdmi_status)"
  [ -n "$CURRENT" ] || continue
  NOW="$(date +%s)"

  # 首次读取只记录初始状态，不做任何动作，避免开机阶段误重启前端。
  if [ -z "$STATE" ]; then
    STATE="$CURRENT"
    STABLE_AT="$NOW"
    continue
  fi

  if [ "$CURRENT" != "$STATE" ]; then
    hlog "hdmi $STATE -> $CURRENT"
    STATE="$CURRENT"
    PENDING=1
    PENDING_AT="$NOW"
    STABLE_AT="$NOW"
    ATTEMPT=0
    continue
  fi

  # 状态持续稳定一段时间后清空重试计数，避免一次抖动把次数用光。
  [ $((NOW - STABLE_AT)) -ge 60 ] && ATTEMPT=0

  [ "$PENDING" = "1" ] || continue
  # 等状态稳定 8 秒：本机 HDMI 连接器会周期性上报 1~2 秒的假断开，
  # 窗口太短会导致音频、显示反复切换。
  [ $((NOW - PENDING_AT)) -ge 8 ] || continue
  # 前端还没就绪时不动作，避免开机阶段误重启。
  [ -f "$READY" ] || continue
  /usr/bin/systemctl is-active --quiet r50x-frontend.service || continue
  # 游戏运行中不重启；游戏退出后 resume 会按当前显示重新初始化。
  if grep -q '"stage": "launching"' "$STATUS" 2>/dev/null; then
    continue
  fi
  # 同一次状态变化最多处理 4 次，两次之间至少间隔 10 秒。
  [ "$ATTEMPT" -ge 4 ] && continue
  [ $((NOW - LAST_TRY)) -lt 10 ] && continue

  PENDING=0
  ATTEMPT=$((ATTEMPT + 1))
  LAST_TRY="$NOW"

  if [ "$STATE" = "connected" ]; then
    audio_hdmi
  else
    # 内核把内屏连接器标成 disconnected 后不会自行恢复，必须强制拉回。
    if [ -n "$DSI_STATUS" ]; then
      echo on > "$DSI_STATUS" 2>/dev/null || true
    fi
    audio_internal
  fi
  hlog "restart #$ATTEMPT for $STATE"
  /usr/bin/systemctl restart r50x-frontend.service
done
