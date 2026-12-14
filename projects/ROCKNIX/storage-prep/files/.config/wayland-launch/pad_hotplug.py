#!/usr/bin/env python3
"""外接 Twin USB 手柄热拔插守护进程。

RetroArch 的 udev 驱动按 /sys/class/input 的目录顺序给手柄编号（绝对序号），
而玩家号是启动时从 /tmp/.retroarch.cfg 里读死的 input_playerN_joypad_index。
外接手柄拔掉后玩家 1 指向的设备已经消失，RetroArch 不会把内置手柄补上去，
所以这里改写 appendconfig 里的编号，再给 RetroArch 发 SIGTERM：它会正常退出
并触发 savestate_auto_save，runemu.sh 的循环随即重新启动它，
启动时 savestate_auto_load 把刚才的进度读回来。
"""
import os
import re
import signal
import subprocess
import time
from pathlib import Path

PROC = '/proc/bus/input/devices'
SYS = '/sys/class/input'
APPEND = '/tmp/.retroarch.cfg'
FLAG = '/tmp/.ra_hotplug_restart'
LOG = '/storage/.config/pad-hotplug.log'
BUILTIN = 'retrogame_joypad'
TWIN = 'Twin USB Joystick'
HOTKEYS = '/storage/.config/wayland-launch/twin_hotkeys.sh'
HOTKEY_LINE = re.compile(
    r'input_(enable_hotkey|bind_hold|exit_emulator|menu_toggle|pause_toggle|'
    r'fps_toggle|screenshot|save_state|load_state|rewind|toggle_fast_forward|'
    r'state_slot_increase|state_slot_decrease)(_btn|_axis)?\s*=')


def log(message):
    try:
        with open(LOG, 'a') as handle:
            handle.write('%s %s\n' % (time.strftime('%F %T'), message))
    except OSError:
        pass


def joypads():
    """列出带 js 节点的输入设备：[(event 编号, 名称)]，顺序与 RetroArch 一致。"""
    try:
        blocks = Path(PROC).read_text(errors='replace').split('\n\n')
    except OSError:
        return []
    names = {}
    for block in blocks:
        name = re.search(r'N: Name="(.*)"', block)
        handlers = re.search(r'H: Handlers=(.*)', block)
        if not name or not handlers:
            continue
        handlers = handlers.group(1)
        if not re.search(r'(?<!\S)js\d+(?!\S)', handlers):
            continue
        event = re.search(r'(?<!\S)event(\d+)(?!\S)', handlers)
        if event:
            names[int(event.group(1))] = name.group(1)
    try:
        listing = os.listdir(SYS)
    except OSError:
        return []
    order = []
    for node in listing:
        if not node.startswith('event'):
            continue
        try:
            number = int(node[5:])
        except ValueError:
            continue
        if number in names:
            order.append((number, names[number]))
    return order


def player_slots(events):
    """按外接优先、内置兜底的顺序给出 {玩家号: event 编号}。"""
    twin = [number for number, name in events if TWIN in name]
    builtin = [number for number, name in events if BUILTIN in name]
    slots = {}
    if twin:
        slots[1] = twin[0]
        if len(twin) > 1:
            slots[2] = twin[1]
        if builtin:
            slots[3] = builtin[0]
    elif builtin:
        slots[1] = builtin[0]
    return slots


def rewrite_config(events):
    """把玩家号写回 /tmp/.retroarch.cfg，返回 True 表示文件已更新。"""
    slots = player_slots(events)
    if 1 not in slots:
        return False
    index = {number: rank for rank, (number, _name) in enumerate(events)}
    try:
        lines = Path(APPEND).read_text().splitlines()
    except OSError:
        return False
    wanted = {player: index[number] for player, number in slots.items()}
    result = []
    written = set()
    for line in lines:
        match = re.match(r'input_player(\d)_joypad_index\s*=', line)
        if not match:
            if not HOTKEY_LINE.match(line):
                result.append(line)            # 顺手清掉上一轮的热键行，稍后按新设备重写
            continue
        player = int(match.group(1))
        written.add(player)
        if player in wanted:
            result.append('input_player%d_joypad_index = "%d"' % (player, wanted[player]))
    for player in sorted(wanted):
        if player not in written:
            result.insert(0, 'input_player%d_joypad_index = "%d"' % (player, wanted[player]))
    try:
        Path(APPEND).write_text('\n'.join(result) + '\n')
    except OSError:
        return False
    return True


def retroarch_pids():
    pids = []
    for name in os.listdir('/proc'):
        if not name.isdigit():
            continue
        try:
            cmdline = Path('/proc/%s/cmdline' % name).read_bytes().decode('utf-8', 'replace')
        except OSError:
            continue
        if 'retroarch' in cmdline and '--appendconfig' in cmdline:
            pids.append(int(name))
    return pids


def running_seconds(pid):
    try:
        stat = Path('/proc/%d/stat' % pid).read_text()
        start = float(stat.rsplit(')', 1)[1].split()[19]) / os.sysconf('SC_CLK_TCK')
        uptime = float(Path('/proc/uptime').read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return 0.0
    return uptime - start


def handle_change(pads):
    pids = [pid for pid in retroarch_pids() if running_seconds(pid) > 8]
    if not pids:
        log('手柄变化 %s（模拟器未运行，忽略）' % (pads,))
        return
    if not rewrite_config(pads):
        log('手柄变化 %s（没有可用玩家 1，未改配置）' % (pads,))
        return
    log('手柄变化 %s -> 重启 retroarch %s' % (pads, pids))
    try:
        subprocess.run([HOTKEYS], check=False)
    except OSError:
        pass
    Path(FLAG).write_text('%.0f\n' % time.time())
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def main():
    last = tuple(joypads())
    while True:
        time.sleep(1)
        current = tuple(joypads())
        if current == last:
            continue
        time.sleep(3)                  # 等 USB 枚举稳定，避免接触不良时反复重启
        settled = tuple(joypads())
        last = settled
        if settled == current:
            handle_change(settled)


if __name__ == '__main__':
    main()
