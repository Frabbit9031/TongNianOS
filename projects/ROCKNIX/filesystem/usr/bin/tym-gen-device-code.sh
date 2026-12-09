#!/bin/sh
# 开机生成机器码 → /storage/roms/tym_device/DEVICE_CODE.txt
# 由 tym-device-code.service 调用；先等游戏卡挂载，避免写到 eMMC 的空挂载点。
set -u
OUT_DIR="/storage/roms/tym_device"

mounted() {
    awk '$2 == "/storage/roms" { found = 1 } END { exit !found }' /proc/mounts 2>/dev/null
}

i=0
while [ "$i" -lt 60 ]; do
    mounted && break
    sleep 1
    i=$((i + 1))
done
mounted || exit 0

ser=$(awk -F: '/^Serial/ { gsub(/[ \t\r]/, "", $2); print tolower($2); exit }' /proc/cpuinfo 2>/dev/null)
type=$(cat /sys/block/mmcblk0/device/type 2>/dev/null | tr -d ' \r\n')
emmc=""
if [ "$type" = "MMC" ]; then
    emmc=$(cat /sys/block/mmcblk0/device/cid 2>/dev/null | tr -d ' \r\n' | tr 'A-F' 'a-f')
fi
[ -n "$ser" ] || [ -n "$emmc" ] || exit 1

fp=$(printf 'TYM-MACHINE-V1|%s|%s' "$ser" "$emmc" | sha256sum | awk '{print $1}')

FILE="$OUT_DIR/DEVICE_CODE.txt"
# 已有机器码与当前硬件一致时直接退出，不重写文件及 generated 时间。
if [ -f "$FILE" ] &&
   [ "$(sed -n '1p' "$FILE" | tr -d '\r')" = "TYM_MACHINE_LICENSE" ] &&
   [ "$(sed -n 's/^device_code=//p' "$FILE" | head -n 1 | tr -d '\r')" = "$fp" ]; then
    exit 0
fi

mkdir -p "$OUT_DIR"
tmp="$OUT_DIR/DEVICE_CODE.txt.new"
{
    echo "TYM_MACHINE_LICENSE"
    echo "device_code=$fp"
    echo "generated=$(date '+%Y-%m-%d %H:%M:%S')"
} > "$tmp" && mv -f "$tmp" "$OUT_DIR/DEVICE_CODE.txt"
