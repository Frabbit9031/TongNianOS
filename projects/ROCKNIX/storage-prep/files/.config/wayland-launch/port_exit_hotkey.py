#!/usr/bin/env python3
"""移植游戏（Ports）退出热键守护。

触发条件：先按住 SELECT，再按住 START，两者同时保持 1 秒后结束当前移植游戏。

由 runemu.sh 在启动 ports 游戏前拉起，参数为 runemu.sh 自身的 PID：
    python3 port_exit_hotkey.py <runemu_pid>

实现要点：
- 按键状态按“所有手柄设备合并”判断。外接 Twin 手柄会把按键分散在多个
  event 节点上，只按单个设备判断会导致组合键时灵时不灵。
- 只监听确实上报 BTN_SELECT/BTN_START 的输入设备，内置与外接都覆盖。
- 启动脚本 fork 出游戏本体后自身退出是常见的，所以游戏进程消失时不做退出，
  而是重新扫描，避免热键守护提前结束。
- 游戏先于热键退出时，守护随 runemu 一起结束，不会残留。
"""

import os
import select
import struct
import sys
import time
from pathlib import Path

BTN_SELECT = 0x13A
BTN_START = 0x13B

EV_KEY = 0x01
KEY_PRESS = 1
KEY_RELEASE = 0

# aarch64 上 timeval 为两个 64 位，input_event 共 24 字节
EVENT_FORMAT = 'llHHi'
EVENT_SIZE = struct.calcsize(EVENT_FORMAT)

HOLD_SECONDS = 1.0        # 组合键需要持续按住的时长
SCAN_INTERVAL = 0.2       # 重新定位游戏进程的间隔
POLL_TIMEOUT = 0.05       # select 超时，保证按住时长判断及时
TERM_DELAY = 1.5
LOG_PATH = '/var/log/port_exit_hotkey.log'
PORT_MARKER = b'/storage/roms/ports/'


def log(message):
    try:
        with open(LOG_PATH, 'a', encoding='utf-8') as handle:
            handle.write('%s %s\n' % (time.strftime('%H:%M:%S'), message))
    except OSError:
        pass


def _has_bit(mask_text, code):
    """sysfs capabilities/key 高位在前、低位在后，最后一段是 bit0-63。"""
    if not mask_text:
        return False
    words = mask_text.split()
    words.reverse()
    index, bit = divmod(code, 64)
    if index >= len(words):
        return False
    return bool(int(words[index], 16) >> bit & 1)


def open_gamepad_devices():
    """打开同时具备 SELECT 与 START 的输入设备。"""
    devices = []
    for node in sorted(Path('/sys/class/input').glob('event*')):
        key_file = node / 'device' / 'capabilities' / 'key'
        try:
            key_caps = key_file.read_text().strip()
        except OSError:
            continue
        if not (_has_bit(key_caps, BTN_SELECT) and _has_bit(key_caps, BTN_START)):
            continue
        try:
            fd = os.open('/dev/input/%s' % node.name, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as error:
            log('打开 /dev/input/%s 失败: %s' % (node.name, error))
            continue
        name_file = node / 'device' / 'name'
        try:
            name = name_file.read_text().strip()
        except OSError:
            name = node.name
        devices.append((fd, node.name, name))
    return devices


def _read_stat(pid):
    try:
        with open('/proc/%d/stat' % pid, 'rb') as handle:
            raw = handle.read().decode('utf-8', 'replace')
    except OSError:
        return None
    _, _, tail = raw.rpartition(')')
    fields = tail.split()
    if len(fields) < 2:
        return None
    try:
        return {'pid': pid, 'ppid': int(fields[1]), 'state': fields[0]}
    except (IndexError, ValueError):
        return None


def child_pids(parent_pid):
    result = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        info = _read_stat(int(entry.name))
        if info and info['ppid'] == parent_pid and info['state'] != 'Z':
            result.append(info['pid'])
    return result


def process_tree(root_pid):
    children = {}
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        info = _read_stat(int(entry.name))
        if info and info['state'] != 'Z':
            children.setdefault(info['ppid'], []).append(info['pid'])

    ordered, stack = [], [root_pid]
    while stack:
        pid = stack.pop()
        ordered.append(pid)
        stack.extend(children.get(pid, []))
    return ordered


def find_game_root(runemu_pid, excluded):
    for pid in child_pids(runemu_pid):
        if pid in excluded or pid == os.getpid():
            continue
        try:
            name = Path('/proc/%d/comm' % pid).read_text().strip()
        except OSError:
            name = ''
        if name in ('sway', 'Xwayland'):
            excluded.add(pid)
            continue
        return pid
    return None


def _cmdline(pid):
    try:
        return Path('/proc/%d/cmdline' % pid).read_bytes()
    except OSError:
        return b''


def _cwd(pid):
    try:
        return os.readlink('/proc/%d/cwd' % pid)
    except OSError:
        return ''


def port_related_pids():
    """兜底：扫出属于 ports 游戏会话的进程。

    tym_loader 这类外壳会再拉起 wine/box86，父进程先退出后子进程会变成孤儿，
    只按进程树清理会漏，这里按命令行再兜一层。
    有些游戏是用相对路径启动的（./wiliwili、./loader 等），命令行里没有
    ports 目录，所以同时按工作目录判断。
    """
    pids = set()
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == os.getpid():
            continue
        raw = _cmdline(pid)
        if raw and b'port_exit_hotkey' in raw:
            continue
        matched = bool(raw) and PORT_MARKER in raw
        if not matched:
            matched = _cwd(pid).startswith('/storage/roms/ports')
        if matched:
            pids.add(pid)
    return pids


def terminate_game(root_pid, runemu_pid=None):
    pids = port_related_pids()
    if root_pid:
        pids |= set(process_tree(root_pid))
    pids.discard(os.getpid())
    if runemu_pid is not None:
        pids.discard(runemu_pid)
    pids.discard(1)

    log('结束进程: %s' % sorted(pids))
    for pid in sorted(pids, reverse=True):
        try:
            os.kill(pid, 15)
        except OSError:
            pass

    deadline = time.time() + TERM_DELAY
    while time.time() < deadline:
        if not any(_read_stat(pid) for pid in pids):
            return
        time.sleep(0.1)

    for pid in sorted(pids, reverse=True):
        if _read_stat(pid):
            try:
                os.kill(pid, 9)
            except OSError:
                pass


def main():
    if len(sys.argv) < 2 or not sys.argv[1].isdigit():
        print('用法: port_exit_hotkey.py <runemu_pid>', file=sys.stderr)
        return 2
    runemu_pid = int(sys.argv[1])

    devices = open_gamepad_devices()
    if not devices:
        log('未找到同时具备 SELECT/START 的手柄，守护退出')
        return 0
    log('守护启动，监听: %s' % ', '.join(name for _, _, name in devices))

    # 不要用启动瞬间的子进程快照当排除列表：守护与游戏几乎同时启动，
    # 快照很可能已经包含游戏本体，导致之后永远定位不到游戏进程。
    excluded = set()
    # 按键按设备合并：只要任一设备仍按住即视为按住
    held = {BTN_SELECT: set(), BTN_START: set()}
    start_pressed_after_select = False
    combo_since = None
    root_pid = None
    last_scan = 0.0

    while True:
        if not _read_stat(runemu_pid):
            log('runemu 已退出，守护结束')
            return 0

        now = time.time()

        # 游戏进程可能 fork 后父进程先退出，这里持续重新定位，不提前结束守护
        if root_pid is None or not _read_stat(root_pid):
            if root_pid is not None:
                log('游戏进程 pid=%d 已退出，重新扫描' % root_pid)
                root_pid = None
            if now - last_scan > SCAN_INTERVAL:
                last_scan = now
                root_pid = find_game_root(runemu_pid, excluded)
                if root_pid is not None:
                    log('已定位游戏进程 pid=%d' % root_pid)

        readable, _, _ = select.select([fd for fd, _, _ in devices], [], [], POLL_TIMEOUT)
        for fd in readable:
            try:
                data = os.read(fd, EVENT_SIZE * 32)
            except OSError:
                continue
            for offset in range(0, len(data) - EVENT_SIZE + 1, EVENT_SIZE):
                _, _, event_type, code, value = struct.unpack(
                    EVENT_FORMAT, data[offset:offset + EVENT_SIZE])
                if event_type != EV_KEY or code not in (BTN_SELECT, BTN_START):
                    continue
                if value == KEY_PRESS:
                    # 先按 SELECT、再按 START 才算有效组合
                    if code == BTN_START and held[BTN_SELECT]:
                        start_pressed_after_select = True
                    held[code].add(fd)
                elif value == KEY_RELEASE:
                    held[code].discard(fd)
                    # 多接口设备会重复上报，必须等该键在所有设备都松开才重置
                    if code == BTN_START and not held[BTN_START]:
                        start_pressed_after_select = False
                        combo_since = None
                    if code == BTN_SELECT and not held[BTN_SELECT]:
                        start_pressed_after_select = False
                        combo_since = None

        combo_now = (start_pressed_after_select
                     and held[BTN_SELECT] and held[BTN_START])
        if combo_now:
            if combo_since is None:
                combo_since = now
            elif now - combo_since >= HOLD_SECONDS:
                log('检测到 SELECT+START 保持 %.1fs，结束游戏' % HOLD_SECONDS)
                # 不再依赖“启动瞬间的快照”判断游戏进程：守护启动与游戏启动存在竞态，
                # 快照可能已经把游戏当成既有子进程排除掉，导致一个进程都没杀。
                terminate_game(root_pid, runemu_pid)
                return 0
        else:
            combo_since = None


if __name__ == '__main__':
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:
        import traceback
        log('异常退出:\n%s' % traceback.format_exc())
        raise
