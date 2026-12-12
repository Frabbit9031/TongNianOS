#!/bin/sh
# udev 的 99-hdmi.rules 在 HDMI 接入(含 DRM change 事件)时会把 rk817 的
# Playback Path 设为 OFF，前提是电视自己有 HDMI 声卡。本机 rk628-sound 注册失败，
# 没有 HDMI 声卡，结果就是整机静音。
# 只在"当前确实是 OFF"时恢复喇叭，不影响用户主动选择的蓝牙/耳机通路。
grep -qi hdmi /proc/asound/cards 2>/dev/null && exit 0
cur=$(amixer -c 0 cget name="Playback Path" 2>/dev/null | tail -n1 | sed 's/.*values=//')
[ "$cur" = "0" ] || exit 0
amixer -c 0 cset name="Playback Path" SPK >/dev/null 2>&1
