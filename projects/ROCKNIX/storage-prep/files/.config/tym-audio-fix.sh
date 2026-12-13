#!/bin/sh
# 本机 rk628 HDMI 声卡在驱动层存在，但只有 HDMI 热插入后重建音频设备才会出现
# 可用的 PipeWire sink。没有可用 HDMI sink 时，ROCKNIX 的 hdmi-speaker 仍会把
# rk817 的 Playback Path 设为 OFF，结果喇叭被静音、电视又没有输出，整机静音。
# 这里以「是否存在可用 HDMI sink」为判据，没有就强制恢复 Playback Path=SPK。

. /etc/profile 2>/dev/null || true

has_hdmi_sink() {
  pactl list short sinks 2>/dev/null | grep -q rk628
}

apply() {
  has_hdmi_sink && return 0
  cur=$(amixer -c "${ALSA_PRIMARY_CARD:-0}" cget name="Playback Path" 2>/dev/null | tail -n1 | sed 's/.*values=//')
  [ "$cur" = "2" ] && return 0
  amixer -c "${ALSA_PRIMARY_CARD:-0}" cset name="Playback Path" SPK >/dev/null 2>&1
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
