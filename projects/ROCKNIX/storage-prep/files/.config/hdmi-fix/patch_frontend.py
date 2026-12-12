#!/usr/bin/env python3
"""向西范任意门前端的 frontend_boot.py 注入"接电视走 HDMI"补丁。

设计成锚点插入而非整文件覆盖，这样镜像里前端版本不同也不会写坏；
任何锚点缺失都直接退出且不改动文件。
"""
import os
import sys

MARK = 'R50X_HDMI_DISPLAY_FIX'
ANCHOR_CONST = "SHA256 = re.compile(r'[0-9a-f]{64}\\Z')"
ANCHOR_RUN = "    def run(self):"

BLOCK = '''
# R50X_HDMI_DISPLAY_FIX 接电视时把内屏 connector 强制置为 off：SDL2 KMSDRM
# 只枚举 connected 的 connector，内屏被排除后桌面才会输出到 HDMI；
# 写回 detect 即可恢复内屏。
DRM_ROOT = Path('/sys/class/drm')
HDMI_CONNECTOR = DRM_ROOT / 'card0-HDMI-A-1/status'
INTERNAL_CONNECTOR = DRM_ROOT / 'card0-DSI-1/status'
KEEP_INTERNAL = CONFIG_ROOT / 'keep-internal-display'
AUDIO_FIX = '/storage/.config/tym-hdmi-mute-fix.sh'


def schedule_audio_restore():
    """改 connector 会再触发 udev 的 HDMI 规则把喇叭通路置 OFF，延后恢复。"""
    command = 'sleep 3; /bin/sh %s; sleep 4; /bin/sh %s' % (AUDIO_FIX, AUDIO_FIX)
    try:
        subprocess.Popen(['/bin/sh', '-c', command], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        pass


def select_output_connector():
    """按电视是否接入对齐内屏 connector 的强制状态，返回 (目标, 原因)。"""
    if KEEP_INTERNAL.exists():
        return 'internal', 'keep_internal_display'
    try:
        hdmi = HDMI_CONNECTOR.read_text(encoding='ascii').strip()
        current = INTERNAL_CONNECTOR.read_text(encoding='ascii').strip()
    except OSError:
        return 'internal', 'drm_status_unavailable'
    forced = current == 'off'
    if hdmi == 'connected':
        if not forced:
            try:
                INTERNAL_CONNECTOR.write_text('off\\n', encoding='ascii')
            except OSError:
                return 'internal', 'force_off_failed'
        return 'hdmi', 'hdmi_connected'
    if forced:
        try:
            INTERNAL_CONNECTOR.write_text('detect\\n', encoding='ascii')
        except OSError:
            return 'hdmi', 'restore_failed'
        return 'internal', 'internal_restored'
    return 'internal', 'internal_default'
'''

CALL = '''
        # R50X_HDMI_DISPLAY_FIX 先决定输出 connector，再做启动画面/SDL 初始化，
        # 避免内屏抢到 KMSDRM 导致桌面永远不出电视。
        target, note = select_output_connector()
        self.log('display_output', target=target, note=note)
        schedule_audio_restore()'''


def main(path):
    with open(path, encoding='utf-8') as stream:
        source = stream.read()
    if MARK in source or 'def select_output_connector' in source:
        print('已含补丁，跳过')
        return 0
    if ANCHOR_CONST not in source:
        print('锚点 A 缺失（版本不符），未改动')
        return 2
    if ANCHOR_RUN not in source:
        print('锚点 B 缺失（版本不符），未改动')
        return 3
    if 'from pathlib import Path' not in source:
        print('缺少 pathlib 导入，未改动')
        return 4

    patched = source.replace(ANCHOR_CONST, ANCHOR_CONST + BLOCK, 1)
    patched = patched.replace(ANCHOR_RUN, ANCHOR_RUN + CALL, 1)
    if 'import subprocess' not in patched:
        patched = patched.replace('import os', 'import os\nimport subprocess', 1)

    try:
        compile(patched, path, 'exec')
    except SyntaxError as exc:
        print('注入后语法校验失败：%s' % exc)
        return 5

    temporary = path + '.tmp-patch'
    with open(temporary, 'w', encoding='utf-8') as stream:
        stream.write(patched)
    os.chmod(temporary, 0o755)
    os.replace(temporary, path)
    print('注入完成')
    return 0


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print('用法：patch_frontend.py <frontend_boot.py>')
        sys.exit(9)
    sys.exit(main(sys.argv[1]))
