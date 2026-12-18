#!/usr/bin/env python3
"""解锁任意门前端的「模拟器核心」切换。

镜像里 es_systems.cfg 的模拟器名统一是 retroarch，而 launcher.py 的
_installation_status 只认 libretro / retrorun，于是所有核心都被判成
「尚未核对安装位置」，游戏管理里只剩「使用原系统设置」一项。

这里按锚点把它改成三种名字都认，并同步 emmc-installed.json 里
launcher.py 的 SHA256（清单不匹配时前端会拒绝启动、直接回退原界面）。

幂等：已含标记时只核对清单哈希，不重复改写。
锚点缺失（前端版本变化）时直接退出，不动任何文件。
"""
import hashlib
import os
import re
import shutil
import sys

APP_DEFAULT = '/storage/.config/r50x-frontend/app/launcher.py'
MANIFEST_DEFAULT = '/storage/.config/r50x-frontend/emmc-installed.json'
MARK = "'retrorun', 'retroarch'"

ANCHOR_IF = "if emulator in ('libretro', 'retrorun'):"
FIXED_IF = "if emulator in ('libretro', 'retrorun', 'retroarch'):"
ANCHOR_RUN = "runner = 'retroarch' if emulator == 'libretro' else 'retrorun'"
FIXED_RUN = "runner = 'retrorun' if emulator == 'retrorun' else 'retroarch'"


def sync_manifest(manifest, digest):
    """只替换哈希值，其余字节原样保留，避免清单体积与格式变动。"""
    with open(manifest, encoding='utf-8', newline='') as stream:
        raw = stream.read()
    updated, count = re.subn(r'("launcher\.py"\s*:\s*")[0-9a-f]{64}(")',
                             r'\g<1>' + digest + r'\g<2>', raw)
    if count != 1:
        return '清单里 launcher.py 条目数异常：%d' % count
    temporary = manifest + '.tmp-cores'
    with open(temporary, 'w', encoding='utf-8', newline='') as stream:
        stream.write(updated)
    os.replace(temporary, manifest)
    return ''


def main(app, manifest):
    if not os.path.isfile(app) or not os.path.isfile(manifest):
        print('前端文件或清单不存在，跳过')
        return 0

    with open(app, encoding='utf-8', newline='') as stream:
        source = stream.read()

    changed = False
    if MARK not in source:
        if ANCHOR_IF not in source or ANCHOR_RUN not in source:
            print('锚点缺失（前端版本不符），未改动')
            return 2
        patched = source.replace(ANCHOR_IF, FIXED_IF, 1)
        patched = patched.replace(ANCHOR_RUN, FIXED_RUN, 1)
        try:
            compile(patched, app, 'exec')
        except SyntaxError as exc:
            print('注入后语法校验失败：%s' % exc)
            return 3
        if not os.path.isfile(app + '.bak-cores'):
            shutil.copy2(app, app + '.bak-cores')
        temporary = app + '.tmp-cores'
        with open(temporary, 'w', encoding='utf-8', newline='') as stream:
            stream.write(patched)
        os.chmod(temporary, 0o755)
        os.replace(temporary, app)
        changed = True

    with open(app, 'rb') as stream:
        digest = hashlib.sha256(stream.read()).hexdigest()
    problem = sync_manifest(manifest, digest)
    if problem:
        print(problem)
        return 4

    print('核心切换已解锁' if changed else '已含补丁，清单哈希已核对')
    return 0


if __name__ == '__main__':
    if len(sys.argv) == 3:
        sys.exit(main(sys.argv[1], sys.argv[2]))
    sys.exit(main(APP_DEFAULT, MANIFEST_DEFAULT))
