#!/bin/sh
# 本机 HDMI 输出没有独立声卡（rk628-sound 未能注册为 ASoC card），
# ROCKNIX 的 hdmi-speaker 在 HDMI 插入时会把 rk817 的 Playback Path 设为 OFF，
# 结果喇叭被静音、电视又没有声卡，整机静音。
# 这里在确认没有 HDMI 声卡时强制恢复 Playback Path=SPK。

apply() {
  grep -qi hdmi /proc/asound/cards 2>/dev/null && return 0
  cur=$(amixer -c 0 cget name="Playback Path" 2>/dev/null | tail -n1 | sed 's/.*values=//')
  [ "$cur" = "2" ] && return 0
  amixer -c 0 cset name="Playback Path" SPK >/dev/null 2>&1
}

case "$1" in
  watch)
    i=0
    while [ $i -lt 20 ]; do
      sleep 2
      apply
      i=$((i+1))
    done
    ;;
  *)
    apply
    ;;
esac
