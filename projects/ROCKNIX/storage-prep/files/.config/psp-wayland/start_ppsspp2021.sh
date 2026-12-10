#!/bin/sh
# SPDX-License-Identifier: GPL-2.0
# Copyright (C) 2023 JELOS (https://github.com/JustEnoughLinuxOS)

. /etc/profile
set_kill set "-9 PPSSPPSDL"

SOURCE_DIR="/usr/config/ppsspp2021"
CONF_DIR="/storage/.config/ppsspp2021"
PPSSPP_INI="PSP/SYSTEM/ppsspp.ini"

# Check if conf dir exists
if [ ! -d "${CONF_DIR}" ]
then
  cp -rf ${SOURCE_DIR} ${CONF_DIR}
fi

# Check if savestate dir exists
if [ ! -d "/storage/roms/savestates/psp/ppsspp2021-sa" ]; then
  mkdir -p "/storage/roms/savestates/psp/ppsspp2021-sa"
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

# Force Backend as OPENGL as Vulkan is not supported.
sed -i '/^GraphicsBackend =/c\GraphicsBackend = 0 (OPENGL)' ${CONF_DIR}/${PPSSPP_INI}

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

ARG=${1//[\\]/}

if [ "${HW_DEVICE}" = "S905" ]; then
  # Avoid underruns on the vendor HDMI PCM without changing global PipeWire latency.
  export PULSE_LATENCY_MSEC=80
  export PIPEWIRE_LATENCY=2048/48000
fi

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
  echo "Launching /usr/bin/ppsspp2021 ${ARG}"



### FrabbitOS: 按 1202/1.8 的实测最佳值强制设置（每次启动都生效）
FB_CONF=/storage/.config/ppsspp2021/PSP/SYSTEM/ppsspp.ini
mkdir -p "$(dirname "${FB_CONF}")"
# 首次运行没有 ini 时先落一个中文模板，避免 PPSSPP 自己生成英文默认值
if [ ! -f "${FB_CONF}" ]; then
  printf '[General]\nLanguage = zh_CN\n' > "${FB_CONF}"
fi
if [ -f "${FB_CONF}" ]; then
  # 界面语言固定中文（只动 [General] 的 Language，不动 [SystemParam] 的数值项）。
  # 官方模板 ini 没有 Language 行，仅替换会漏掉首次启动，故无此行时插入到 [General] 段首。
  if grep -q '^Language = ' "${FB_CONF}" 2>/dev/null; then
    awk 'BEGIN{done=0} !done && /^Language = /{print "Language = zh_CN"; done=1; next} {print}' "${FB_CONF}" > "${FB_CONF}.tmp" && mv "${FB_CONF}.tmp" "${FB_CONF}"
  else
    awk 'BEGIN{done=0} !done && index($0,"[General]")>0 {print; print "Language = zh_CN"; done=1; next} {print} END{if(!done){print "[General]"; print "Language = zh_CN"}}' "${FB_CONF}" > "${FB_CONF}.tmp" && mv "${FB_CONF}.tmp" "${FB_CONF}"
  fi
  sed -i 's/^CPUCore = .*/CPUCore = 1/' "${FB_CONF}"
  sed -i 's/^FrameSkip = .*/FrameSkip = 1/' "${FB_CONF}"
  sed -i 's/^AutoFrameSkip = .*/AutoFrameSkip = True/' "${FB_CONF}"
  sed -i 's/^CacheFullIsoInRam = .*/CacheFullIsoInRam = False/' "${FB_CONF}"
  sed -i 's/^SkipBufferEffects = .*/SkipBufferEffects = False/' "${FB_CONF}"
  sed -i 's/^InflightFrames = .*/InflightFrames = 2/' "${FB_CONF}"
  sed -i 's/^ShowFPSCounter = .*/ShowFPSCounter = 2/' "${FB_CONF}"
fi
echo performance > /sys/class/devfreq/dmc/governor 2>/dev/null
echo performance > /sys/class/devfreq/ff320000.gpu/governor 2>/dev/null


${EMUPERF} ppsspp2021 --pause-menu-exit "${ARG}"
