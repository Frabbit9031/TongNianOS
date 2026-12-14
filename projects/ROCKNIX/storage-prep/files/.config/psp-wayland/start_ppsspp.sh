#!/bin/sh
# SPDX-License-Identifier: GPL-2.0
# Copyright (C) 2023 JELOS (https://github.com/JustEnoughLinuxOS)

. /etc/profile
set_kill set "-9 ppsspp"

SOURCE_DIR="/usr/config/ppsspp"
CONF_DIR="/storage/.config/ppsspp"
PPSSPP_INI="PSP/SYSTEM/ppsspp.ini"

# Check if conf dir exists
if [ ! -d "${CONF_DIR}" ]
then
  cp -rf ${SOURCE_DIR} ${CONF_DIR}
fi

# Check if savestate dir exists
if [ ! -d "/storage/roms/savestates/psp/ppsspp-sa" ]; then
  mkdir -p "/storage/roms/savestates/psp/ppsspp-sa"
fi

#Emulation Station Features
GAME=$(echo "${1}"| sed "s#^/.*/##")
PLATFORM=$(echo "${2}"| sed "s#^/.*/##")
ASKIP=$(get_setting auto_frame_skip "${PLATFORM}" "${GAME}")
FPS=$(get_setting show_fps "${PLATFORM}" "${GAME}")
IRES=$(get_setting internal_resolution "${PLATFORM}" "${GAME}")
GRENDERER=$(get_setting graphics_backend "${PLATFORM}" "${GAME}")
SKIPB=$(get_setting skip_buffer_effects "${PLATFORM}" "${GAME}")
VSYNC=$(get_setting vsync "${PLATFORM}" "${GAME}")
CLOCK_SPEED=$(get_setting clock_speed "${PLATFORM}" "${GAME}")

#Set the cores to use
CORES=$(get_setting "cores" "${PLATFORM}" "${GAME}")
if [ "${CORES}" = "little" ]; then
  EMUPERF="${SLOW_CORES}"
elif [ "${CORES}" = "big" ]; then
  EMUPERF="${FAST_CORES}"
else
  ### All..
  unset EMUPERF
fi

  #Auto Frame Skip
	if [ "${ASKIP}" = "1" ]; then
		sed -i '/AutoFrameSkip =/c\AutoFrameSkip = True' ${CONF_DIR}/${PPSSPP_INI}
	else
		sed -i '/^AutoFrameSkip =/c\AutoFrameSkip = False' ${CONF_DIR}/${PPSSPP_INI}
        fi

  #Graphics Backend
        if [ "${GRENDERER}" = "opengl" ]; then
                sed -i '/^GraphicsBackend =/c\GraphicsBackend = 0 (OPENGL)' ${CONF_DIR}/${PPSSPP_INI}
        elif [ "${GRENDERER}" = "vulkan" ]; then
                sed -i '/^GraphicsBackend =/c\GraphicsBackend = 3 (VULKAN)' ${CONF_DIR}/${PPSSPP_INI}
        else
		sed -i '/^GraphicsBackend =/c\GraphicsBackend = 3 (VULKAN)' ${CONF_DIR}/${PPSSPP_INI}
	fi

  #Internal Resolution
	if [ "${IRES}" = "2" ]; then
		sed -i '/^InternalResolution/c\InternalResolution = 2' ${CONF_DIR}/${PPSSPP_INI}
	elif [ "${IRES}" = "3" ]; then
		sed -i '/^InternalResolution/c\InternalResolution = 3' ${CONF_DIR}/${PPSSPP_INI}
	elif [ "${IRES}" = "4" ]; then
                sed -i '/^InternalResolution/c\InternalResolution = 4' ${CONF_DIR}/${PPSSPP_INI}
	else
		sed -i '/^InternalResolution/c\InternalResolution = 1' ${CONF_DIR}/${PPSSPP_INI}
        fi

  #Show FPS
	if [ "${FPS}" = "1" ]; then
		sed -i '/^iShowStatusFlags =/c\iShowStatusFlags = 2' ${CONF_DIR}/${PPSSPP_INI}
	else
		sed -i '/^iShowStatusFlags =/c\iShowStatusFlags = 0' ${CONF_DIR}/${PPSSPP_INI}
	fi

  #Skip Buffer Effects
	if [ "${SKIPB}" = "1" ]; then
		sed -i '/^SkipBufferEffects =/c\SkipBufferEffects = True' ${CONF_DIR}/${PPSSPP_INI}
	else
		sed -i '/^SkipBufferEffects =/c\SkipBufferEffects = False' ${CONF_DIR}/${PPSSPP_INI}
	fi

  #VSYNC
	if [ "${VSYNC}" = "1" ]; then
		sed -i '/^VSyncInterval =/c\VSyncInterval = True' ${CONF_DIR}/${PPSSPP_INI}
	else
		sed -i '/^VSyncInterval =/c\VSyncInterval = False' ${CONF_DIR}/${PPSSPP_INI}
	fi

  #Clock Speed
	if [ "${CLOCK_SPEED}" = "222" ]; then
		sed -i '/^CPUSpeed =/c\CPUSpeed = 222' ${CONF_DIR}/${PPSSPP_INI}
  elif [ "${CLOCK_SPEED}" = "333" ]; then
		sed -i '/^CPUSpeed =/c\CPUSpeed = 333' ${CONF_DIR}/${PPSSPP_INI}
	else
		sed -i '/^CPUSpeed =/c\CPUSpeed = 0' ${CONF_DIR}/${PPSSPP_INI}
	fi

#Retroachievements
/usr/bin/cheevos_ppsspp.sh

ARG=${1//[\\]/}

if [ "${HW_DEVICE}" = "S905" ]; then
  # Avoid underruns on the vendor HDMI PCM without changing global PipeWire latency.
  export PULSE_LATENCY_MSEC=80
  export PIPEWIRE_LATENCY=2048/48000
fi

# Debugging info:
  echo "GAME set to: ${GAME}"
  echo "PLATFORM set to: ${PLATFORM}"
  echo "CONF DIR: ${CONF_DIR}/${PPSSPP_INI}"
  echo "CPU CORES set to: ${EMUPERF}"
  echo "AUTO FRAME SKIP set to: ${ASKIP}"
  echo "GRAPHICS RENDERER set to: ${GRENDERER}"
  echo "INTERNAL RESOLUTION set to: ${IRES}"
  echo "FPS set to: ${FPS}"
  echo "SKIP BUFFER EFFECTS set to: ${SKIPB}"
  echo "VSYNC set to: ${VSYNC}"
  echo "Launching /usr/bin/ppsspp ${ARG}"



### TongNianOS: 按 1202/1.8 的实测最佳值强制设置（每次启动都生效）
# 新版 PPSSPP 界面语言同样固定中文（有 Language 行则替换，无则插入 [General] 段首）
LANG_CONF="${CONF_DIR}/${PPSSPP_INI}"
if [ -f "${LANG_CONF}" ]; then
  if grep -q '^Language = ' "${LANG_CONF}" 2>/dev/null; then
    awk 'BEGIN{done=0} !done && /^Language = /{print "Language = zh_CN"; done=1; next} {print}' "${LANG_CONF}" > "${LANG_CONF}.tmp" && mv "${LANG_CONF}.tmp" "${LANG_CONF}"
  else
    awk 'BEGIN{done=0} !done && index($0,"[General]")>0 {print; print "Language = zh_CN"; done=1; next} {print} END{if(!done){print "[General]"; print "Language = zh_CN"}}' "${LANG_CONF}" > "${LANG_CONF}.tmp" && mv "${LANG_CONF}.tmp" "${LANG_CONF}"
  fi
fi
FB_CONF=/storage/.config/ppsspp2021/PSP/SYSTEM/ppsspp.ini
if [ -f "${FB_CONF}" ]; then
  sed -i 's/^CPUCore = .*/CPUCore = 1/' "${FB_CONF}"
  sed -i 's/^FrameSkip = .*/FrameSkip = 1/' "${FB_CONF}"
  sed -i 's/^AutoFrameSkip = .*/AutoFrameSkip = True/' "${FB_CONF}"
  sed -i 's/^CacheFullIsoInRam = .*/CacheFullIsoInRam = False/' "${FB_CONF}"
  sed -i 's/^SkipBufferEffects = .*/SkipBufferEffects = False/' "${FB_CONF}"
  sed -i 's/^InflightFrames = .*/InflightFrames = 2/' "${FB_CONF}"
  sed -i 's/^ShowFPSCounter = .*/ShowFPSCounter = 2/' "${FB_CONF}"
fi
# 关闭“延迟纹理缓存”加速项：否则汉化/日文文字会先乱码、下一帧才恢复正常
# （PPSSPP 官方排障页对“字体被替换成别的字符”的首选解法）
fix_lazy_tex() {
  f="$1"
  [ -f "$f" ] || return 0
  if grep -q '^TextureBackoffCache = ' "$f" 2>/dev/null; then
    sed -i 's/^TextureBackoffCache = .*/TextureBackoffCache = False/' "$f"
  elif grep -q '^\[Graphics\]' "$f" 2>/dev/null; then
    sed -i '/^\[Graphics\]/a TextureBackoffCache = False' "$f"
  fi
}
fix_lazy_tex "${LANG_CONF}"
fix_lazy_tex "${FB_CONF}"

# 每次启动重写按键映射：
# 1) PPSSPP 用手柄的 SDL 设备序号做编号（10=第 0 个手柄，11=第 1 个…），而拔掉外接
#    Twin 手柄后 PPSSPP 不会重新编号，内置手柄仍按原来的序号（一般是 12）上报按键，
#    所以这里把 10/11/12 三个序号都绑成同一套按键（PPSSPP 每个按键最多 3 条映射）。
# 2) SELECT+B 呼出菜单：显式绑定 Pause，屏蔽 PPSSPP 自带的默认菜单键
#    （012-pause.patch 默认把 Pause 绑在 左摇杆按下 / SELECT / L2 上）；
#    实际触发走虚拟手柄的 guide 按钮，物理手柄的 guide 映射已在 gamecontrollerdb 中删除。
PSP_CTRL="${CONF_DIR}/PSP/SYSTEM/controls.ini"
cat > "${PSP_CTRL}" <<'PSPCTRL'
[ControlMapping]
Up = 10-19,11-19,12-19
Down = 10-20,11-20,12-20
Left = 10-21,11-21,12-21
Right = 10-22,11-22,12-22
Circle = 10-190,11-190,12-190
Cross = 10-189,11-189,12-189
Square = 10-188,11-188,12-188
Triangle = 10-191,11-191,12-191
Start = 10-197,11-197,12-197
Select = 10-196,11-196,12-196
L = 10-193,11-193,12-193
R = 10-192,11-192,12-192
An.Up = 10-4003,11-4003,12-4003
An.Down = 10-4002,11-4002,12-4002
An.Left = 10-4001,11-4001,12-4001
An.Right = 10-4000,11-4000,12-4000
Pause = 11-316,12-316,13-316
Save State = 10-4010,11-4010,12-4010
Load State = 10-4008,11-4008,12-4008
PSPCTRL

COMBO_PID=""
if [ -f "/storage/.config/psp-wayland/psp_combo_menu.py" ] && command -v python3 >/dev/null 2>&1; then
  python3 "/storage/.config/psp-wayland/psp_combo_menu.py" >/dev/null 2>&1 &
  COMBO_PID=$!
  trap '[ -n "${COMBO_PID}" ] && kill ${COMBO_PID} 2>/dev/null' EXIT
fi

echo performance > /sys/class/devfreq/dmc/governor 2>/dev/null
echo performance > /sys/class/devfreq/ff320000.gpu/governor 2>/dev/null


${EMUPERF} ppsspp --pause-menu-exit "${ARG}"
