#!/bin/bash

. /etc/profile

romfile="$1"
if [ -z "$romfile" ]; then
    echo "Usage: $0 <game.xp3>"
    exit 2
fi

prodir="/storage/.config/krkr2"
package_dir="/usr/config/krkr2"

if [ ! -d "$prodir" ]; then
    if [ -d "$package_dir" ]; then
        mkdir -p "/storage/.config"
        cp -rf "$package_dir" "/storage/.config/"
    else
        mkdir -p "$prodir"
    fi
    chmod -R 777 "$prodir"
fi

if [ ! -f "$prodir/krkr2.gptk" ] && [ -f "$package_dir/krkr2.gptk" ]; then
    cp -f "$package_dir/krkr2.gptk" "$prodir/krkr2.gptk"
fi

if [ -x "$prodir/krkr2_sdl2" ]; then
    krkr2_bin="$prodir/krkr2_sdl2"
elif [ -x "$package_dir/krkr2_sdl2" ]; then
    krkr2_bin="$package_dir/krkr2_sdl2"
else
    echo "KrKr2 executable not found"
    exit 1
fi

if command -v set_kill >/dev/null 2>&1; then
    set_kill set "-9 $(basename "$krkr2_bin")"
fi

chmod 666 /dev/uinput 2>/dev/null || true
cd "$prodir" || exit 1
rm -f ./log.txt

# 先起虚拟鼠标，再起 sway，保证 sway 启动时能枚举到指针设备
gptokeyb -k "krkr2_sdl2" -c "$prodir/krkr2.gptk" &
gptokeyb_pid=$!

sway_started=0
runtime_dir="/var/run/0-runtime-dir"

cleanup() {
    kill -9 "$gptokeyb_pid" 2>/dev/null || true
    if [ "$sway_started" = 1 ]; then
        systemctl stop sway.service 2>/dev/null || true
        systemctl mask sway.service --runtime 2>/dev/null || true
    fi
}
trap cleanup EXIT INT TERM

# 临时开启 sway：Wayland 下游戏才有可见光标
systemctl unmask sway.service --runtime 2>/dev/null || true
if systemctl start sway.service 2>/dev/null; then
    sway_started=1
fi

for _ in $(seq 1 50); do
    [ -S "$runtime_dir/wayland-1" ] && break
    sleep 0.1
done

if [ "$sway_started" = 1 ] && [ -S "$runtime_dir/wayland-1" ]; then
    export XDG_RUNTIME_DIR="$runtime_dir"
    export WAYLAND_DISPLAY=wayland-1
    export SDL_VIDEODRIVER=wayland
else
    # sway 没起来时退回 KMSDRM，至少保证游戏能启动
    export SDL_VIDEODRIVER=kmsdrm
    unset WAYLAND_DISPLAY
fi

"$krkr2_bin" "$romfile" 2>&1 | tee -a ./log.txt
exit_code=${PIPESTATUS[0]}
exit "$exit_code"
