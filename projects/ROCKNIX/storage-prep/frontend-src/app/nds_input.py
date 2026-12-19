"""NDS（Drastic）外接手柄自适应。

Drastic 只读取 SDL 0 号手柄，而内置 retrogame_joypad 开机固定占 0 号。
插着外接手柄时，用 SDL_GAMECONTROLLER_IGNORE_DEVICES 把内置手柄从
Drastic 的 SDL 设备表里剔除，编号顺延后外接手柄成为 0 号，同时换成
外接手柄的按键映射；未插外接手柄时恢复镜像内的原厂映射。

环境变量只作用于 Drastic 子进程，前端自身的输入不受影响。
"""
from __future__ import annotations

import os
from pathlib import Path

BUILTIN_NAME = 'retrogame_joypad'
DRADIR = Path('/storage/.config/drastic')
CONFIG = DRADIR / 'config' / 'drastic.cfg'
GPTK = DRADIR / 'drastic.gptk'
FACTORY = Path('/usr/config/drastic')
IGNORE_VAR = 'SDL_GAMECONTROLLER_IGNORE_DEVICES'


def _text(path):
    try:
        return path.read_text(encoding='utf-8', errors='replace').strip()
    except OSError:
        return ''


def _device(node):
    """读取 js 节点的名称与十六进制 VID/PID，缺字段时返回 None。"""
    name = _text(node / 'device' / 'name')
    vendor = _text(node / 'device' / 'id' / 'vendor')
    product = _text(node / 'device' / 'id' / 'product')
    if not name or not vendor or not product:
        return None
    try:
        return name, int(vendor, 16), int(product, 16)
    except ValueError:
        return None


def scan(root=Path('/sys/class/input')):
    """返回 (内置手柄 (名称, VID, PID) 或 None, 是否插着外接手柄)。

    只遍历 js*，键盘、电源键这类没有摇杆的输入设备不算外接手柄。
    """
    builtin, external = None, False
    for node in sorted(root.glob('js*')):
        parsed = _device(node)
        if parsed is None:
            continue
        if parsed[0] == BUILTIN_NAME:
            builtin = parsed
        else:
            external = True
    return builtin, external


def _install(source, target):
    """内容有变化才替换，避免每次启动都重写用户在 Drastic 里的设置。"""
    data = source.read_bytes()
    if target.is_file() and target.read_bytes() == data:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + '.tmp')
    temporary.write_bytes(data)
    os.chmod(temporary, 0o644)
    temporary.replace(target)


def configure(assets):
    """按是否插着外接手柄切换映射，返回 (子进程环境变量, 说明)。

    模板缺失或写入失败都不阻止启动，继续沿用当前文件。
    """
    builtin, external = scan()
    if external:
        sources = (assets / 'drastic.cfg.usb', assets / 'drastic.gptk.usb')
        note = '外接手柄'
    else:
        sources = (FACTORY / 'config' / 'drastic.cfg', FACTORY / 'drastic.gptk')
        note = '内置手柄'
    env = {}
    if external and builtin is not None:
        # 只让 Drastic 看到外接手柄，前端仍在同时使用两个手柄。
        env[IGNORE_VAR] = '0x%04x/0x%04x' % (builtin[1], builtin[2])
    missing = [item.name for item in sources if not item.is_file()]
    if missing:
        return env, note + '：缺少 ' + '、'.join(missing) + '，沿用现有映射'
    try:
        _install(sources[0], CONFIG)
        _install(sources[1], GPTK)
    except OSError as exc:
        return env, note + '：映射写入失败 ' + str(exc)
    return env, note + '：映射已就绪'
