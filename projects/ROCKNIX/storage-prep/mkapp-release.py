#!/usr/bin/env python3
"""以「镜像内置前端」为基线生成累积应用更新包。

为什么用镜像分卷当基线：mkapp-package.py 打的是差异包，只看 base 与 new 的不同。
如果 base 取「上一版」，那么停留在更老版本的用户安装后只会得到少量新文件，
版本号却显示最新，形成新旧混合的前端。改成从镜像分卷解出基线后，任意版本
的用户安装最新包，都会得到「镜像基线 + 全部前端改动」，一步到位。

基线随镜像自动前进：重打 r50x-frontend.tar.gz.001/.002 之后，下一次出包
的基线就是新镜像里的前端，无需额外维护快照目录。

用法::

    python mkapp-release.py --version 2026.12.20.6 --out release \\
        --notes "..." --new-frontend D:\\work\\temp_fe\\r50x-frontend

分卷默认取本目录下的 r50x-frontend.tar.gz.*，可用 --parts-dir 指定。
打包过程会临时改写 --new-frontend 的 app-version.json，结束后自动还原。
"""
from __future__ import annotations

import argparse
import runpy
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGER = HERE / 'mkapp-package.py'
ROOT = 'r50x-frontend'


def join_parts(parts_dir, target):
    """把 .001/.002 分卷按序拼回一个 gzip 文件。"""
    parts = sorted(Path(parts_dir).glob('r50x-frontend.tar.gz.*'))
    if not parts:
        raise SystemExit('找不到前端分卷: ' + str(Path(parts_dir) / 'r50x-frontend.tar.gz.*'))
    with target.open('wb') as stream:
        for part in parts:
            with part.open('rb') as source:
                shutil.copyfileobj(source, stream, 1024 * 1024)
    return parts


def extract_base(archive, dest):
    """解出分卷里的前端根目录。"""
    with tarfile.open(archive, 'r:gz') as tar:
        try:
            tar.extractall(dest, filter='data')
        except TypeError:
            # 旧版 Python 不支持 filter 参数。
            tar.extractall(dest)
    base = Path(dest) / ROOT
    if not base.is_dir():
        raise SystemExit('分卷内缺少 ' + ROOT + ' 目录')
    return base


def main():
    parser = argparse.ArgumentParser(description='以镜像内置前端为基线生成累积更新包')
    parser.add_argument('--version', required=True, help='形如 2026.12.20.6')
    parser.add_argument('--out', required=True, help='输出目录')
    parser.add_argument('--new-frontend', required=True, help='当前前端工作副本')
    parser.add_argument('--notes', default='', help='更新说明')
    parser.add_argument('--parts-dir', default=str(HERE), help='镜像分卷所在目录')
    parser.add_argument('--keep-base', action='store_true', help='保留解出的基线目录便于排查')
    arguments = parser.parse_args()

    new_frontend = Path(arguments.new_frontend)
    version_file = new_frontend / 'app' / 'app-version.json'
    if not version_file.is_file():
        raise SystemExit('缺少版本文件: ' + str(version_file))
    original = version_file.read_text(encoding='utf-8')

    staging = Path(tempfile.mkdtemp(prefix='mkapp-base-'))
    try:
        archive = staging / 'frontend.tar.gz'
        parts = join_parts(arguments.parts_dir, archive)
        base = extract_base(archive, staging)
        print('基线: 镜像分卷 ' + str(len(parts)) + ' 个，已解出 ' + str(base))
        sys.argv = [
            str(PACKAGER),
            '--version', arguments.version,
            '--out', arguments.out,
            '--base-frontend', str(base),
            '--new-frontend', str(new_frontend),
        ]
        if arguments.notes:
            sys.argv += ['--notes', arguments.notes]
        runpy.run_path(str(PACKAGER), run_name='__main__')
    finally:
        # 打包器会把新版本号写进工作副本，这里还原，保持工作区干净。
        version_file.write_text(original, encoding='utf-8')
        if arguments.keep_base:
            print('基线目录已保留: ' + str(staging))
        else:
            shutil.rmtree(staging, ignore_errors=True)


if __name__ == '__main__':
    main()
