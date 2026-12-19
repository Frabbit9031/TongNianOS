#!/usr/bin/env python3
"""生成二级（level 2）前端增量包，以及「应用更新」使用的发布描述。

约定：包内只出现改动的文件，安装由掌机开机时的 apply-update.py 完成。
输出两个文件到 --out 目录::

    TongNianOS-app-<版本>.zip   增量包本体
    app-release.json            发布描述（固定随 app-latest 标签上传）

用法::

    python mkapp-package.py --version 2026.12.20.1 --out dist \
        --base-frontend old/r50x-frontend --new-frontend new/r50x-frontend \
        --base-config old/.config --new-config new/.config \
        --notes "修复 PSP 按键映射"

--base-* 与 --new-* 成对出现；只比较传入的目录，未传入的层不参与打包。
两份前端目录里的 data/ 默认跳过（属于用户数据），可用 --include-data 打开。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

ZIP_DATE = (2026, 1, 1, 0, 0, 0)
SKIP_NAMES = {'.DS_Store', 'Thumbs.db', '__pycache__'}
SKIP_SUFFIX = ('.pyc', '.pyo', '.refresh', '.r50x-pkg.tmp')
# 更新链自身文件：打包器主动排除，与 apply-update.py 的保护清单保持一致。
PROTECTED_RELATIVE = {
    'apply-update.py', 'frontend_boot.py', 'emmc-installed.json',
    'r50x-frontend.service',
}
PROTECTED_CONFIG = {'autostart/r50x-setup.sh'}

# (包内目录前缀, target 名, 目标内路径前缀)
FRONTEND_MAP = (
    ('app', 'frontend-app', 'app/'),
    ('data', 'frontend-data', 'data/'),
    ('runtime', 'frontend-runtime', 'runtime/'),
    ('tools', 'frontend-tools', 'tools/'),
    ('bin', 'frontend-bin', 'bin/'),
)
CONFIG_MAP = (
    ('autostart', 'autostart', 'autostart/'),
    ('retroarch', 'retroarch-config', 'retroarch/'),
    ('emulationstation', 'emulationstation-config', 'emulationstation/'),
    ('emuelec', 'emuelec-config', 'emuelec/'),
    ('profile.d', 'profile-d', 'profile.d/'),
    ('psp-wayland', 'psp-wayland', 'psp-wayland/'),
    ('ppsspp', 'ppsspp-config', 'ppsspp/'),
    ('ppsspp2021', 'ppsspp2021-config', 'ppsspp2021/'),
    ('drastic', 'drastic-config', 'drastic/'),
    ('wayland-launch', 'wayland-launch', 'wayland-launch/'),
    ('sway', 'sway-config', 'sway/'),
    ('hdmi-fix', 'hdmi-fix', 'hdmi-fix/'),
    ('frontend-fix', 'frontend-fix', 'frontend-fix/'),
    ('tools-launch', 'tools-launch', 'tools-launch/'),
)
# .config 根目录下的单文件脚本使用 storage-config 精确白名单。
CONFIG_FILES = ('tym-guard.sh', 'tym-audio-fix.sh', 'tym-hdmi-mute-fix.sh',
                'tym-hdmi-watch.sh', 'tym-kernellog.sh')


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def skipped(name):
    return name in SKIP_NAMES or name.endswith(SKIP_SUFFIX)


def scan(root):
    """返回 {相对路径: 绝对路径}，只收普通文件。"""
    files = {}
    root = Path(root)
    if not root.is_dir():
        return files
    for current, dirs, names in os.walk(root):
        dirs[:] = sorted(name for name in dirs if not skipped(name))
        for name in sorted(names):
            if skipped(name):
                continue
            path = Path(current) / name
            if path.is_file() and not path.is_symlink():
                files[path.relative_to(root).as_posix()] = path
    return files


def compare(base_root, new_root):
    """返回 (新增或修改, 删除) 两组相对路径。"""
    base = scan(base_root) if base_root else {}
    new = scan(new_root) if new_root else {}
    changed = sorted(rel for rel, path in new.items()
                     if rel not in base or digest(path) != digest(base[rel]))
    removed = sorted(rel for rel in base if rel not in new)
    return changed, removed


def collect(arguments):
    """把 CLI 参数展开成逐个 target 的写入/删除清单。"""
    layers = []
    for target, prefix, base_name, new_name in (
            ('frontend', None, arguments.base_frontend, arguments.new_frontend),
            ('config', None, arguments.base_config, arguments.new_config)):
        if bool(base_name) != bool(new_name):
            raise SystemExit('--base-' + target + ' 与 --new-' + target + ' 必须成对提供')
        if base_name:
            if not Path(new_name).is_dir():
                raise SystemExit('新目录不存在: ' + str(new_name))
            layers.append((target, base_name, new_name))
    if not layers:
        raise SystemExit('至少提供一组 --base-* 与 --new-* 目录')

    writes, deletes, skipped_files = [], [], []
    for layer, base_root, new_root in layers:
        changed, removed = compare(base_root, new_root)
        mapping = FRONTEND_MAP if layer == 'frontend' else CONFIG_MAP
        for rel in changed:
            target = _target_for(layer, rel, mapping, arguments.include_data)
            if target is None:
                skipped_files.append(rel)
                continue
            target_name, prefix, inner = target
            writes.append({'target': target_name, 'source': prefix + inner,
                           'path': inner, 'file': Path(new_root) / rel,
                           'relative': rel})
        for rel in removed:
            target = _target_for(layer, rel, mapping, arguments.include_data)
            if target is None:
                skipped_files.append(rel)
                continue
            target_name, prefix, inner = target
            if layer == 'config' and '/' not in rel and rel in CONFIG_FILES:
                target_name, inner = 'storage-config', rel
            if target_name == 'storage-config' and ('/' in rel or rel not in CONFIG_FILES):
                skipped_files.append(rel)
                continue
            deletes.append({'target': target_name, 'path': inner, 'relative': rel})
    return writes, deletes, skipped_files


def _target_for(layer, rel, mapping, include_data):
    if layer == 'frontend':
        head = rel.split('/', 1)[0]
        if rel in PROTECTED_RELATIVE:
            return None
        if head in ('data',) and not include_data:
            return None
        if '/' not in rel:
            return None
        for prefix, target, inner in mapping:
            if head == prefix:
                if rel in ('data',):
                    return None
                return target, inner, rel[len(prefix) + 1:]
        return None
    if rel in PROTECTED_CONFIG:
        return None
    if '/' not in rel:
        if rel in CONFIG_FILES:
            return 'storage-config', 'config/', rel
        return None
    head = rel.split('/', 1)[0]
    for prefix, target, inner in mapping:
        if head == prefix:
            return target, inner, rel[len(prefix) + 1:]
    return None


def build_manifest(writes, deletes, package_id):
    components = {}
    for item in writes:
        component = components.setdefault(item['target'], {'files': [], 'delete': []})
        component['files'].append({
            'source': item['source'], 'path': item['path'], 'sha256': item['sha256'],
            **({'mode': '755'} if item['source'].endswith('.sh') else {}),
        })
    for item in deletes:
        components.setdefault(item['target'], {'files': [], 'delete': []})
        components[item['target']]['delete'].append(item['path'])
    return {
        'schema': 2, 'level': 2, 'id': package_id, 'min_updater': 2,
        'components': [
            {'id': name, 'target': name, 'files': value['files'],
             'delete': sorted(value['delete'])}
            for name, value in sorted(components.items())],
    }


def main():
    parser = argparse.ArgumentParser(description='生成二级前端增量包与发布描述')
    parser.add_argument('--version', required=True, help='形如 2026.12.20.1')
    parser.add_argument('--out', required=True, help='输出目录')
    parser.add_argument('--base-frontend', help='上一版前端根目录')
    parser.add_argument('--new-frontend', help='当前前端根目录')
    parser.add_argument('--base-config', help='上一版 /storage/.config 副本')
    parser.add_argument('--new-config', help='当前 /storage/.config 副本')
    parser.add_argument('--notes', default='', help='更新说明，显示在掌机确认页')
    parser.add_argument('--include-data', action='store_true',
                        help='同时打包前端 data/ 目录（默认跳过用户数据）')
    arguments = parser.parse_args()

    # 版本文件必须跟随 --version，避免与包内其它文件版本不一致。
    version_file = Path(arguments.new_frontend) / 'app' / 'app-version.json'
    if version_file.is_file():
        version_file.write_text(
            json.dumps({'version': arguments.version, 'channel': 'app'},
                       ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    writes, deletes, skipped_files = collect(arguments)
    if skipped_files:
        print('未映射、已跳过: ' + ', '.join(skipped_files[:8]) +
              (' …' if len(skipped_files) > 8 else ''))
    if not writes and not deletes:
        raise SystemExit('两个版本之间没有差异，未生成更新包')

    for item in writes:
        item['sha256'] = digest(item['file'])
    package_id = 'app-' + arguments.version
    manifest = build_manifest(writes, deletes, package_id)

    out = Path(arguments.out)
    out.mkdir(parents=True, exist_ok=True)
    name = 'TongNianOS-app-' + arguments.version + '.zip'
    archive_path = out / name
    with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for member, data in _members(manifest, arguments.version, arguments.notes):
            info = zipfile.ZipInfo(member, ZIP_DATE)
            info.external_attr = (0o755 if member.endswith('.sh') else 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
        for item in writes:
            info = zipfile.ZipInfo(item['source'], ZIP_DATE)
            info.external_attr = (0o755 if item['source'].endswith('.sh') else 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, item['file'].read_bytes())

    size = archive_path.stat().st_size
    release = {
        'schema': 1, 'version': arguments.version, 'file': name, 'size': size,
        'sha256': digest(archive_path), 'notes': _notes(arguments.notes),
        'files': len(writes), 'deleted': len(deletes),
    }
    (out / 'app-release.json').write_text(
        json.dumps(release, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('已生成 ' + str(archive_path))
    print('文件 ' + str(len(writes)) + ' 个，删除 ' + str(len(deletes)) + ' 项，' +
          '%.2f MB' % (size / 1048576))
    print('发布描述 ' + str(out / 'app-release.json'))
    return 0


def _notes(value):
    """更新说明保留换行，掌机确认页按行分条显示，最多 6 行、240 字。"""
    rows = [row.strip() for row in str(value).splitlines() if row.strip()][:6]
    return '\n'.join(rows)[:240]


def _members(manifest, version, notes):
    description = (' '.join((version + ' ' + notes).split()))[:200]
    yield ('manifest.json', json.dumps(manifest, ensure_ascii=False,
                                       separators=(',', ':')).encode('utf-8'))
    yield ('version.txt', description.encode('utf-8'))


if __name__ == '__main__':
    sys.exit(main())
