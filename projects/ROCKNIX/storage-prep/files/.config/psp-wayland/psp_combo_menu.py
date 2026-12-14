#!/usr/bin/env python3
"""SELECT + B 同时按住 -> 通过虚拟手柄发送 BTN_MODE(guide)，呼出 PPSSPP 菜单。

PPSSPP 只读取手柄事件、不响应键盘注入，因此这里创建一个虚拟手柄。
PPSSPP 对 SDL 的 guide 按钮会直接呼出菜单；外壳 M 键在驱动里就是 BTN_MODE
(guide)，为了不让 M 键也能呼出，已在 SDL gamecontrollerdb 里把物理手柄的
guide 映射删掉，只保留本虚拟手柄的 guide。
"""
import ctypes
import fcntl
import os
import select
import struct
import time

EVENT = struct.Struct('llHHi')
EV_KEY, EV_SYN = 0x01, 0x00
BTN_MODE = 316  # 仅虚拟手柄可用：物理手柄的 guide 映射已移除
BTN_SELECT = 314
KEY_SELECT = 353
# Twin USB Joystick (0810:0001) 报告 288~299 这组码，不发标准 BTN_SELECT(314)。
SELECT_CODES = (KEY_SELECT, BTN_SELECT, 296)
BTN_SOUTH = 304
BTN_EAST = 305   # Twin 20bc:5500 模式下 B 键发标准 BTN_EAST
# Twin 0810 的 B 键发 289；内柄与 20bc 模式走 BTN_SOUTH/BTN_EAST。
FACE_CODES = (BTN_SOUTH, BTN_EAST, 289)

UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_DEV_SETUP = 0x405C5503
UI_DEV_CREATE = 0x5501
DEVICE_HINTS = ('retrogame_joypad', 'adc-keys', 'Twin USB Joystick')


def device_paths():
    paths = []
    try:
        text = open('/proc/bus/input/devices', encoding='utf-8', errors='replace').read()
    except OSError:
        return paths
    for block in text.split('\n\n'):
        if not any(h in block for h in DEVICE_HINTS):
            continue
        for line in block.splitlines():
            if line.startswith('H: Handlers='):
                for tok in line.split('=', 1)[1].split():
                    if tok.startswith('event'):
                        paths.append('/dev/input/' + tok)
    return paths


class UinputSetup(ctypes.Structure):
    _fields_ = [('bustype', ctypes.c_uint16), ('vendor', ctypes.c_uint16),
                ('product', ctypes.c_uint16), ('version', ctypes.c_uint16),
                ('name', ctypes.c_char * 80), ('ff_effects_max', ctypes.c_uint32)]


class PadInjector:
    def __init__(self):
        self.fd = None
        try:
            fd = os.open('/dev/uinput', os.O_WRONLY | os.O_NONBLOCK)
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
            for code in (BTN_MODE, BTN_SOUTH, BTN_SELECT):
                fcntl.ioctl(fd, UI_SET_KEYBIT, code)
            setup = UinputSetup()
            setup.bustype = 0x03
            setup.vendor = 0x1209
            setup.product = 0x0002
            setup.version = 1
            setup.name = b'tongnian-combo-pad'
            fcntl.ioctl(fd, UI_DEV_SETUP, setup)
            fcntl.ioctl(fd, UI_DEV_CREATE)
            self.fd = fd
        except OSError:
            self.fd = None

    def tap_mode(self):
        if self.fd is None:
            return
        os.write(self.fd, EVENT.pack(0, 0, EV_KEY, BTN_MODE, 1))
        os.write(self.fd, EVENT.pack(0, 0, EV_SYN, 0, 0))
        time.sleep(0.06)
        os.write(self.fd, EVENT.pack(0, 0, EV_KEY, BTN_MODE, 0))
        os.write(self.fd, EVENT.pack(0, 0, EV_SYN, 0, 0))


def main():
    fds = []
    for path in device_paths():
        try:
            fds.append(os.open(path, os.O_RDONLY | os.O_NONBLOCK))
        except OSError:
            pass
    if not fds:
        return
    injector = PadInjector()
    state = {}
    fired = False
    while True:
        try:
            ready, _, _ = select.select(fds, [], [], 0.2)
        except (OSError, ValueError):
            break
        for fd in ready:
            try:
                data = os.read(fd, EVENT.size * 64)
            except OSError:
                continue
            for off in range(0, len(data) - EVENT.size + 1, EVENT.size):
                _, _, etype, code, value = EVENT.unpack_from(data, off)
                if etype != EV_KEY:
                    continue
                state[code] = bool(value)
                select_down = any(state.get(c, False) for c in SELECT_CODES)
                face_down = any(state.get(c, False) for c in FACE_CODES)
                if select_down and face_down and not fired:
                    fired = True
                    injector.tap_mode()
                elif not (select_down and face_down):
                    fired = False


if __name__ == '__main__':
    main()
