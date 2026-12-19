"""在线功能更新：查询发布信息，下载并校验前端增量包，交给本地更新队列。

发布约定：GitHub Release 固定使用 ``app-latest`` 标签，包含两个资产
``app-release.json`` 与 ``TongNianOS-app-<版本>.zip``。固定标签让下载地址
保持稳定，前端无需调用 API，避免多台机器同一出口 IP 触发限流。

本模块只负责取包和校验；安装仍由开机时的 apply-update.py 完成，重启动作
由设置界面发起。任何异常都转成 UpdateError 的中文提示，不向界面暴露内部细节。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urljoin

from update_store import UpdateError, UpdateStore

RELEASE_URL = ('https://github.com/Frabbit9031/TongNianOS/releases/download/'
               'app-latest/app-release.json')
USER_AGENT = 'TongNianOS-AppUpdate/1'
RELEASE_LIMIT = 64 * 1024
RESERVE = 128 * 1024**2
CHUNK = 256 * 1024
CONNECT_TIMEOUT = 20
READ_TIMEOUT = 60
VERSION_PATTERN = re.compile(r'[0-9]{4}\.[0-9]{2}\.[0-9]{2}(?:\.[0-9]{1,3})?')
SHA256_PATTERN = re.compile(r'[0-9a-f]{64}')
NAME_PATTERN = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.zip')


def _notes(value, limit=240, max_lines=6):
    """保留换行让更新内容分条显示，去掉控制字符并限制行数与长度。"""
    if not isinstance(value, str):
        return ''
    text = ''.join(char if char == '\n' or (ord(char) >= 32 and ord(char) != 127) else ' '
                   for char in value)
    rows = [row.strip() for row in text.splitlines() if row.strip()][:max_lines]
    return '\n'.join(rows)[:limit]


def version_tuple(value):
    """把 2026.12.20.1 这类版本转成可比较的整数元组。"""
    if not isinstance(value, str) or not VERSION_PATTERN.fullmatch(value):
        raise UpdateError('版本号格式无效。')
    return tuple(int(part) for part in value.split('.'))


def local_version(base):
    """读取随包发布的版本标记；缺失或损坏时回退到安装清单版本。"""
    try:
        data = json.loads((Path(base) / 'app' / 'app-version.json').read_text(encoding='utf-8'))
        version = data.get('version') if isinstance(data, dict) else None
        if isinstance(version, str) and VERSION_PATTERN.fullmatch(version):
            return version
    except (OSError, ValueError, UnicodeError):
        pass
    try:
        data = json.loads((Path(base) / 'emmc-installed.json').read_text(encoding='utf-8'))
        version = data.get('version') if isinstance(data, dict) else None
        if isinstance(version, str) and version:
            return version
    except (OSError, ValueError, UnicodeError):
        pass
    return '未知'


class AppUpdater:
    """查询与下载；对外只暴露 check / fetch / queue 三个动作。"""

    def __init__(self, base, root=None, url=RELEASE_URL, interpreter=None):
        self.base = Path(base)
        self.root = Path(root) if root is not None else Path('/storage/update')
        self.url = url
        self.interpreter = interpreter
        self.info = None

    # ---- 网络 -------------------------------------------------------------
    def _open(self, url):
        request = urllib.request.Request(url, headers={
            'User-Agent': USER_AGENT, 'Accept': 'application/octet-stream, application/json'})
        try:
            return urllib.request.urlopen(request, timeout=CONNECT_TIMEOUT)
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 410):
                raise UpdateError('更新服务器上没有可用的功能更新。') from exc
            if exc.code in (403, 429):
                raise UpdateError('更新服务器暂时限流，请稍后再试。') from exc
            raise UpdateError('更新服务器返回错误（' + str(exc.code) + '）。') from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, 'reason', '')
            if 'CERTIFICATE' in str(reason).upper() or 'SSL' in str(reason).upper():
                raise UpdateError('安全连接失败，请检查设备时间或改用功能包离线更新。') from exc
            raise UpdateError('无法连接更新服务器，请检查 Wi-Fi 后重试。') from exc
        except (OSError, ValueError) as exc:
            raise UpdateError('无法连接更新服务器，请检查 Wi-Fi 后重试。') from exc

    def check(self):
        """返回 {'version','newer','local','size','notes'}；失败抛 UpdateError。"""
        response = self._open(self.url)
        try:
            with response:
                raw = response.read(RELEASE_LIMIT + 1)
        except (OSError, ValueError) as exc:
            raise UpdateError('读取更新信息失败，请检查网络后重试。') from exc
        if len(raw) > RELEASE_LIMIT:
            raise UpdateError('更新信息格式异常。')
        try:
            data = json.loads(raw.decode('utf-8'))
        except (UnicodeError, ValueError) as exc:
            raise UpdateError('更新信息格式异常。') from exc
        if not isinstance(data, dict) or data.get('schema') != 1:
            raise UpdateError('更新信息格式异常。')
        version = data.get('version')
        filename = data.get('file')
        size = data.get('size')
        sha256 = data.get('sha256')
        version_tuple(version)
        if (not isinstance(filename, str) or not NAME_PATTERN.fullmatch(filename)
                or type(size) is not int or not 0 < size <= 512 * 1024**2
                or not isinstance(sha256, str) or not SHA256_PATTERN.fullmatch(sha256.lower())):
            raise UpdateError('更新信息内容无效。')
        local = local_version(self.base)
        try:
            newer = version_tuple(version) > version_tuple(local)
        except UpdateError:
            newer = True
        info = {'version': version, 'file': filename, 'size': size,
                'sha256': sha256.lower(), 'url': urljoin(self.url, filename),
                'notes': _notes(data.get('notes')), 'local': local,
                'newer': newer}
        self.info = info
        return info

    # ---- 下载 -------------------------------------------------------------
    def _store(self):
        options = {'interpreter': self.interpreter} if self.interpreter else {}
        store = UpdateStore(root=self.root, updater=self.base / 'apply-update.py', **options)
        store.check()
        return store

    def fetch(self, info, progress=None, cancel=None):
        """下载到暂存区并发布为待确认包；返回 UpdateStore 元数据。"""
        if not isinstance(info, dict):
            raise UpdateError('更新信息缺失，请重新检查。')
        store = self._store()
        if store.capacity() < info['size'] + RESERVE:
            raise UpdateError('存储空间不足，无法下载功能更新。')
        temporary = store.temporary()
        digest = hashlib.sha256()
        received = 0
        total = info['size']
        reported = 0.0
        try:
            response = self._open(info['url'])
            with response, temporary.open('xb') as stream:
                while True:
                    if cancel is not None and cancel():
                        raise UpdateError('已取消下载，未加入更新队列。')
                    try:
                        chunk = response.read(CHUNK)
                    except (OSError, ValueError) as exc:
                        raise UpdateError('下载中断，请检查网络后重试。') from exc
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > total:
                        raise UpdateError('下载内容超过声明大小，已停止。')
                    stream.write(chunk)
                    digest.update(chunk)
                    if progress is not None:
                        now = time.monotonic()
                        if now - reported > .5:
                            reported = now
                            progress(received, total)
                stream.flush()
            if received != total:
                raise UpdateError('下载不完整，请重试。')
            actual = digest.hexdigest()
            if actual != info['sha256']:
                raise UpdateError('更新包校验失败，已丢弃；请稍后重试。')
            plan = store.inspect(temporary)
            return store.publish(temporary, info['file'], plan, actual)
        finally:
            try:
                store.check()
                temporary.unlink(missing_ok=True)
            except (OSError, UpdateError):
                pass

    # ---- 入队 -------------------------------------------------------------
    def queue(self, metadata):
        """把待确认包放入开机更新队列；返回入队后的元数据。"""
        if not isinstance(metadata, dict):
            raise UpdateError('待确认包信息缺失。')
        return self._store().confirm(metadata['token'], metadata['sha256'])
