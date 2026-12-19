"""RetroArch 局域网联机的持久设置（主机 / 加入）。

只保存“这一台机器要不要联机、对方地址、显示名”，不写 RetroArch 配置、
不改系统设置。真正的命令行参数由 launcher 校验后拼进原系统启动脚本。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from model import atomic_json

MODES = ('off', 'host', 'join')
MODE_NAMES = {'off': '关闭', 'host': '作为主机', 'join': '加入主机'}
DEFAULT_NICK = 'TongNian'
SERVER = re.compile(r'^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}'
                    r'(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$')
NICK = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,15}$')


def _serial_suffix():
    """CPU 序列号后四位；由晶圆烧录，批量生产也不会重复。"""
    try:
        raw = Path('/proc/device-tree/serial-number').read_bytes()
    except OSError:
        return ''
    digits = ''.join(char for char in raw.decode('ascii', 'ignore') if char.isalnum()).upper()
    if len(digits) >= 4 and set(digits) != {'0'}:
        return digits[-4:]
    return ''


def default_nick():
    """默认玩家名带唯一后缀：优先 CPU 序列号，取不到再用网卡地址。"""
    suffix = _serial_suffix()
    if suffix:
        return DEFAULT_NICK + '-' + suffix
    for name in ('wlan0', 'eth0', 'end0'):
        try:
            address = Path('/sys/class/net/' + name + '/address').read_text().strip()
        except OSError:
            continue
        digits = address.replace(':', '').upper()
        if len(digits) >= 4:
            return DEFAULT_NICK + '-' + digits[-4:]
    return DEFAULT_NICK


def valid_server(value):
    return bool(SERVER.fullmatch(str(value or '')))


def valid_nick(value):
    return bool(NICK.fullmatch(str(value or '')))


class NetplayConfig:
    def __init__(self, data_root):
        self.path = Path(data_root) / 'netplay.json'
        self.mode = 'off'
        self.server = ''
        self.nick = default_nick()
        self.load()

    def load(self):
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        mode = raw.get('mode')
        if mode in MODES:
            self.mode = mode
        server = str(raw.get('server') or '')
        if valid_server(server):
            self.server = server
        nick = str(raw.get('nick') or '')
        # 旧版本保存过公用默认名 TongNian：沿用带设备后缀的新默认名，避免同场重名。
        if valid_nick(nick) and nick != DEFAULT_NICK:
            self.nick = nick

    def save(self):
        atomic_json(self.path, {'mode': self.mode, 'server': self.server, 'nick': self.nick})

    def label(self):
        if self.mode == 'host':
            return '作为主机'
        if self.mode == 'join':
            return '加入 ' + (self.server or '未填写地址')
        return '关闭'

    def spec(self):
        """启动游戏用的联机参数；关闭时返回 None。"""
        if self.mode not in ('host', 'join'):
            return None
        return {'mode': self.mode, 'server': self.server, 'nick': self.nick}
