#!/bin/bash
# TongNianOS: tools 启动包装
# 原版 command 是 /usr/bin/foot %ROM%，foot 需要 Wayland 合成器。
# r50x 前端跑在裸 KMS 下，没有 sway，foot 直接报错退出。
# 这里先起 sway，再在 sway 里用 foot 执行脚本，退出后关 sway 还 DRM 给前端。

ROM="$1"
FB_XDG=/var/run/0-runtime-dir
export XDG_RUNTIME_DIR=${FB_XDG}
export WLR_BACKENDS=drm,libinput
export WLR_LIBINPUT_NO_DEVICES=1
export WAYLAND_DISPLAY=wayland-1
export SDL_VIDEODRIVER=wayland
unset DISPLAY
mkdir -p ${FB_XDG}

/usr/bin/sway -c /storage/.config/tools-launch/sway-tools.conf >>/var/log/sway-game.log 2>&1 &
FB_SWAY_PID=$!
FB_WAIT=0
while [ ${FB_WAIT} -lt 100 ]; do
  [ -S "${FB_XDG}/${WAYLAND_DISPLAY}" ] && break
  sleep 0.2
  FB_WAIT=$((FB_WAIT+1))
done
sleep 2

cleanup() {
  kill ${FB_SWAY_PID} 2>/dev/null
  wait ${FB_SWAY_PID} 2>/dev/null
}
trap cleanup EXIT INT TERM

/usr/bin/foot "${ROM}"
RET=$?
sleep 1
exit ${RET}
