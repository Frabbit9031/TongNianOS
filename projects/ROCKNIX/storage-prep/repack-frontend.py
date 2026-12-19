#!/usr/bin/env python3
"""从工作副本重建 r50x-frontend.tar.gz 分卷，并同步安装清单。

镜像里的前端是「整包 tar + emmc-installed.json」：清单记录 app/ 下每个文件的
SHA256，开机时 frontend_boot.py 会逐个校验，不一致就不启动。因此在 Windows
上改过前端源码后必须重新生成清单，否则刷出来的机器会校验失败。

权限位取自上一版 tar（Windows 上没有可用的 Unix 权限），新增文件按 644、
.sh 按 755 处理，避免手写打包把可执行位弄丢。

用法::

    python repack-frontend.py --source D:\\work\\r50x-frontend \
        --previous r50x-frontend.tar.gz.001 --out . --version 0.8.9-emmc
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
from pathlib import Path

PART_SIZE = 90 * 1024 * 1024
SKIP_DIRS = {'__pycache__'}
SKIP_NAMES = {'.DS_Store', 'Thumbs.db'}
SKIP_SUFFIX = ('.pyc', '.pyo', '.refresh', '.r50x-pkg.tmp')
ROOT = 'r50x-frontend'


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def rebuild_manifest(source, version):
    """按 app/ 实际内容重写 emmc-installed.json，返回文件数。"""
    app = Path(source) / 'app'
    if not app.is_dir():
        raise SystemExit('找不到 app 目录: ' + str(app))
    files = {}
    for current, dirs, names in os.walk(app):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS)
        for name in sorted(names):
            if name in SKIP_NAMES or name.endswith(SKIP_SUFFIX):
                continue
            path = Path(current) / name
            if path.is_file() and not path.is_symlink():
                files[path.relative_to(app).as_posix()] = digest(path)
    missing = sorted({item.name for item in app.glob('*.py')} - set(files))
    if missing:
        raise SystemExit('清单缺少主模块: ' + ','.join(missing))
    data = {'schema': 1, 'validated': True, 'version': version, 'files': files}
    target = Path(source) / 'emmc-installed.json'
    temporary = target.with_name(target.name + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2,
                                    sort_keys=True), encoding='utf-8')
    os.replace(temporary, target)
    return len(files)


def previous_modes(parts):
    """读取上一版分卷，返回 {成员名: 权限与属主}。"""
    modes = {}
    if not parts:
        return modes
    data = b''.join(Path(item).read_bytes() for item in parts)
    with tarfile.open(fileobj=gzip.GzipFile(fileobj=io.BytesIO(data)), mode='r:') as archive:
        for member in archive:
            modes[member.name] = (member.mode, member.uid, member.gid, member.uname,
                                  member.gname)
    return modes


def collect(source):
    """按固定顺序返回 (归档内名称, 绝对路径, 是否目录)，并剪掉缓存目录。"""
    entries = []
    root = Path(source)
    for current, dirs, names in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS)
        relative = os.path.relpath(current, root).replace('\\', '/')
        prefix = '' if relative == '.' else relative + '/'
        entries.append((ROOT + '/' + prefix.rstrip('/') if prefix else ROOT, Path(current), True))
        for name in sorted(names):
            if name in SKIP_NAMES or name.endswith(SKIP_SUFFIX):
                continue
            path = Path(current) / name
            if path.is_file() and not path.is_symlink():
                entries.append((ROOT + '/' + prefix + name, path, False))
    entries.sort(key=lambda item: item[0])
    return entries


def main():
    parser = argparse.ArgumentParser(description='重建前端 tar 分卷并同步安装清单')
    parser.add_argument('--source', required=True, help='r50x-frontend 工作副本目录')
    parser.add_argument('--out', required=True, help='输出目录')
    parser.add_argument('--previous', nargs='*', default=[],
                        help='上一版分卷，用于继承权限位')
    parser.add_argument('--version', default='0.8.9-emmc',
                        help='写入安装清单的前端版本，必须与 main.py 的 VERSION 一致')
    arguments = parser.parse_args()

    source = Path(arguments.source)
    if not (source / 'app').is_dir():
        raise SystemExit('源目录不像前端根目录: ' + str(source))
    count = rebuild_manifest(source, arguments.version)
    print('安装清单已更新，app 文件 ' + str(count) + ' 个')

    modes = previous_modes(arguments.previous)
    out = Path(arguments.out)
    out.mkdir(parents=True, exist_ok=True)
    archive_path = out / 'r50x-frontend.tar.gz'
    with gzip.open(archive_path, 'wb', compresslevel=6) as compressed:
        with tarfile.open(fileobj=compressed, mode='w', format=tarfile.GNU_FORMAT) as archive:
            for name, path, is_dir in collect(source):
                info = tarfile.TarInfo(name)
                info.mtime = 1767225600
                info.uid, info.gid = (modes.get(name) or (0, 0, 0, 'root', 'root'))[1:3]
                info.uname, info.gname = (modes.get(name) or (0, 0, 0, 'root', 'root'))[3:5]
                if is_dir:
                    info.type = tarfile.DIRTYPE
                    info.mode = (modes.get(name) or (0o755,))[0]
                    archive.addfile(info)
                    continue
                info.size = path.stat().st_size
                mode = (modes.get(name) or (0,))[0]
                if not mode:
                    executable = path.suffix == '.sh' or path.parent.name == 'bin'
                    mode = 0o755 if executable else 0o644
                info.mode = mode
                with path.open('rb') as stream:
                    archive.addfile(info, stream)

    for stale in out.glob('r50x-frontend.tar.gz.[0-9][0-9][0-9]'):
        stale.unlink()
    data = archive_path.read_bytes()
    for index in range(0, max(1, (len(data) + PART_SIZE - 1) // PART_SIZE)):
        part = out / ('r50x-frontend.tar.gz.%03d' % (index + 1))
        part.write_bytes(data[index * PART_SIZE:(index + 1) * PART_SIZE])
    archive_path.unlink()
    parts = sorted(out.glob('r50x-frontend.tar.gz.[0-9][0-9][0-9]'))
    print('已生成 ' + str(len(parts)) + ' 个分卷，共 %.1f MB' % (len(data) / 1048576))
    for part in parts:
        print('  ' + part.name + '  ' + str(part.stat().st_size))
    return 0


if __name__ == '__main__':
    sys.exit(main())
