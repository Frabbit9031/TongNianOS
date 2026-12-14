#!/bin/bash
# 外接 Twin USB 手柄（PS/PS2 双口转接器）在两种 USB 模式下的按键编号完全不同：
#   0810:0001  整机插着手柄开机时才会出现，热键编号沿用 retroarch.cfg 里的 8/9
#   20bc:5500  运行中拔插或冷启动都会落到的默认 HID 模式，RA 的 udev 编号是
#              0..14（select=10, start=11, x=3, y=4, L1=6, R1=7, L2=8, R2=9）
# 没有外接手柄时玩家 1 是内置手柄（A=1 B=0 X=2 Y=3 L=4 R=5 L2=6 R2=7 SELECT=8 START=9），
# 主配置里那套热键编号是按 0810 手柄写的，套到内置手柄上会错位，所以这里按内置手柄补一套。
# runemu.sh 用 --appendconfig 传入 /tmp/.retroarch.cfg，setsettings 每次都会重写，
# 所以热键只能在这里按当前模式追加，覆盖主配置里固定那套编号。

cfg=/tmp/.retroarch.cfg
[ -f "$cfg" ] || exit 0

mode=""
for vendor in /sys/bus/usb/devices/*/idVendor; do
    [ -r "$vendor" ] || continue
    case "$(cat "$vendor" 2>/dev/null)" in
        0810) mode=0810 ;;
        20bc) mode=20bc; break ;;
    esac
done

if [ "$mode" = "20bc" ]; then
    # 20bc 模式的按键编号与库里的 0810 版完全不同，必须有专用 autoconfig，
    # 否则 RetroArch 匹配不到（设备名/VID/PID 都不一致）会退回默认映射，ABXY 错乱。
    # /tmp/joypads 由 setsettings.sh 每次重建，本脚本在它之后、RetroArch 启动前执行。
    if [ -d /tmp/joypads ] && [ -f /storage/.config/wayland-launch/Twin_USB_Joystick_20bc.cfg ]; then
        cp -f /storage/.config/wayland-launch/Twin_USB_Joystick_20bc.cfg /tmp/joypads/ 2>/dev/null || true
    fi
    cat >> "$cfg" <<'EOF'
input_enable_hotkey_btn = "10"
input_bind_hold = "10"
input_exit_emulator_btn = "11"
input_menu_toggle_btn = "3"
input_menu_toggle_gamepad_combo = "0"
input_save_state_btn = "7"
input_load_state_btn = "6"
input_rewind_btn = "8"
input_toggle_fast_forward_btn = "9"
input_pause_toggle_btn = "0"
input_fps_toggle_btn = "1"
input_screenshot_btn = "4"
EOF
    exit 0
fi

# 0810 模式：主配置里的热键编号正好对应这只手柄，不需要覆盖
[ "$mode" = "0810" ] && exit 0

# 内置手柄（SELECT+A=暂停、SELECT+B=帧率、SELECT+X=菜单、SELECT+Y=截图）
cat >> "$cfg" <<'EOF'
input_enable_hotkey_btn = "8"
input_bind_hold = "8"
input_exit_emulator_btn = "9"
input_state_slot_increase_btn = "nul"
input_state_slot_decrease_btn = "nul"
input_pause_toggle_btn = "1"
input_fps_toggle_btn = "0"
input_menu_toggle_btn = "2"
input_screenshot_btn = "3"
input_load_state_btn = "4"
input_save_state_btn = "5"
input_rewind_btn = "6"
input_toggle_fast_forward_btn = "7"
input_rewind_axis = "nul"
input_toggle_fast_forward_axis = "nul"
input_menu_toggle_gamepad_combo = "0"
EOF
