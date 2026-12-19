"""Bounded adapter for this device's existing EmuELEC launcher.

This module does not execute XML command strings or write ES/RetroArch configs.
The vendor launcher DOES update its own settings as on a normal ES game launch.
All calls use argv plus shell=False. Rendering, sound and joystick handles must
be closed by before_launch; after_return must recreate them and refresh input.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from exit_watcher import ExitWatcher


SYSTEMS_PATH = '/storage/.config/emulationstation/es_systems.cfg'
LAUNCHER_PATH = '/usr/bin/runemu.sh'
SYSTEM_CONFIG_PATH = '/storage/.config/system/configs/system.cfg'
TOKEN = re.compile(r'^[A-Za-z0-9_.+-]+$')
OVERRIDE_KEY = re.compile(r'^([A-Za-z0-9_+-]+)(?:\[("(?:[^"\\]|\\.)*")\])?[.-](emulator|core)$')
# 联机参数会进入原系统脚本的命令行，必须在拼装前就限定字符集。
NETPLAY_SERVER = re.compile(r'^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}'
                            r'(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$')
NETPLAY_NICK = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,15}$')
# 本机 es_systems.cfg 把 RetroArch 写成 retroarch；libretro/retrorun 是其它机器的写法。
RETROARCH_EMULATORS = ('libretro', 'retroarch', 'retrorun')
EMULATOR_TEMPLATE = ['/usr/bin/runemu.sh', '%ROM%', '-P%SYSTEM%', '--core=%CORE%',
                     '--emulator=%EMULATOR%', '--controllers=%CONTROLLERSCONFIG%']
PORT_TEMPLATE = ['/usr/bin/bash', '%ROM%', '-P%SYSTEM%', '--core=%CORE%',
                 '--emulator=%EMULATOR%', '--controllers=%CONTROLLERSCONFIG%']

# 仅登记已从本次厂家镜像启动脚本核对的独立模拟器入口及实际程序。
# 其他独立模拟器保持原系统默认启动能力，但不猜测新增可选入口。
STANDALONE_FILES = {
    ('AdvanceMame', 'AdvanceMame'): (
        ('mame', 'arcade', 'cps1', 'cps2', 'cps3'),
        ('/usr/bin/advmame.sh', '/usr/bin/advmame')),
    ('FBNEOSA', 'FbneoSA'): (
        ('mame', 'arcade', 'cps1', 'cps2', 'cps3', 'fbn', 'neogeo'),
        ('/usr/bin/fbneo.sh', '/usr/bin/fbneo')),
    ('flycastsa', 'flycastsa'): (
        ('dreamcast', 'naomi', 'atomiswave'),
        ('/usr/bin/flycast.sh', '/usr/bin/flycast')),
    ('PPSSPPSDL', 'PPSSPPSDL'): (
        ('psp', 'pspminis'), ('/usr/bin/ppsspp.sh', '/usr/bin/PPSSPPSDL')),
    ('mupen64plussa', 'rice'): (
        ('n64',), ('/usr/bin/m64p.sh', '/usr/bin/mupen64plus',
                   '/usr/local/lib/mupen64plus/mupen64plus-video-rice.so')),
    ('mupen64plussa', 'glide64mk2'): (
        ('n64',), ('/usr/bin/m64p.sh', '/usr/bin/mupen64plus',
                   '/usr/local/lib/mupen64plus/mupen64plus-video-glide64mk2.so')),
}


class LaunchError(ValueError):
    pass


class DisplayRestoreError(RuntimeError):
    """Fatal to this UI session: the outer entry must return control to ES."""
    pass


@dataclass(frozen=True)
class LaunchPlan:
    argv: tuple
    system: str
    rom: str
    emulator: str
    core: str
    warnings: tuple = ()


@dataclass(frozen=True)
class LaunchResult:
    returncode: int
    elapsed: float
    log_path: str
    error: str = ''

    @property
    def ok(self):
        # This reports launcher exit status, not proof that a game reached play.
        return self.returncode == 0


def controllers_from_args(argv):
    """Preserve the controller payload passed by ES to the outer ports script.

    Forward the original script's "$@" to Python, rather than flattening them
    into a shell string. The launcher uses the last --controllers= payload.
    """
    values = [str(arg).split('=', 1)[1] for arg in argv if str(arg).startswith('--controllers=')]
    return values[-1] if values else ''


def _safe_token(value, label):
    if not value or not TOKEN.fullmatch(str(value)):
        raise LaunchError('无效的' + label)
    return str(value)


def _text(value, label):
    value = str(value)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise LaunchError(label + '包含控制字符')
    return value


def read_emulator_overrides(path):
    """Read only emulator/core keys; ignore credentials and other settings.

    On this device the active file contains basename selectors such as
    arcade["photoy2k.zip"].core=fbalpha2012. Values are never evaluated.
    """
    result = {}
    if path is None:
        return result
    try:
        with Path(path).open('r', encoding='utf-8-sig', errors='strict') as stream:
            for raw_line in stream:
                line = raw_line.strip()
                if not line or line.startswith(('#', ';')) or '=' not in line:
                    continue
                key, value = line.split('=', 1)
                match = OVERRIDE_KEY.fullmatch(key.strip())
                if not match:
                    continue
                system, quoted_rom, field = match.groups()
                try:
                    rom = json.loads(quoted_rom) if quoted_rom else None
                except (ValueError, TypeError):
                    continue
                value = value.strip()
                # Empty/default choices request the XML fallback. They must
                # clear any earlier duplicate key rather than keep stale data.
                if not value or value.lower() in ('auto', 'default'):
                    result.pop((system, rom, field), None)
                    continue
                result[(system, rom, field)] = _safe_token(value, '原系统核心配置')
    except FileNotFoundError:
        return result
    except (OSError, UnicodeError) as exc:
        raise LaunchError('无法读取原系统的模拟器设置，请返回原系统检查。') from exc
    return result


class GameLauncher:
    def __init__(self, systems_path=SYSTEMS_PATH, controllers='', log_dir=None,
                 launcher_path=LAUNCHER_PATH, allow_ports=True, overrides=None,
                 system_config_path=SYSTEM_CONFIG_PATH):
        self.systems_path = Path(systems_path)
        self.controllers = _text(controllers, '手柄参数')
        self.log_dir = Path(log_dir or Path(__file__).resolve().parent.parent / 'data' / 'logs')
        self.launcher_path = str(launcher_path)
        self.allow_ports = bool(allow_ports)
        # Explicit per-system choices supplied by the catalog/config adapter.
        # Never silently execute an emulator/core pair absent from es_systems.cfg.
        self.overrides = dict(overrides or {})
        self.system_config_path = system_config_path
        self.systems = {}
        for node in ET.parse(self.systems_path).getroot().findall('system'):
            name = node.findtext('name', '').strip()
            self.systems[name] = node

    def _installation_status(self, system, emulator, core, *, check_files=True):
        """核对厂商实际使用的文件，不能把 XML 声明当成程序已安装。"""
        required = [self.launcher_path]
        if emulator in ('libretro', 'retrorun'):
            runner = 'retroarch' if emulator == 'libretro' else 'retrorun'
            if '_32b' in core:
                runner += '32'
            # 厂商通过 overlay 挂载 /tmp/cores；只检查实际运行目录，不能
            # 因只读底层仍有文件而错误地宣称当前挂载中的核心可用。
            required += ['/usr/bin/' + runner, '/tmp/cores/' + core + '_libretro.so']
        elif (emulator, core) in STANDALONE_FILES:
            systems, files = STANDALONE_FILES[(emulator, core)]
            if system not in systems:
                return False, '尚未核对这个平台的独立模拟器入口。'
            required += list(files)
        elif system == 'nds' and emulator == 'nds' and core in ('drastic', 'drastic_opt'):
            # start_drastic.sh 只在整个配置目录不存在时复制模板，因此已有
            # 目录缺少程序不能用模板文件冒充当前安装完整。
            folder = Path('/storage/.config/drastic')
            if not folder.is_dir():
                folder = Path('/usr/config/drastic')
            required += ['/usr/bin/start_drastic.sh', str(folder / 'drastic'),
                         str(folder / 'gptokeyb'), str(folder / 'drastic.gptk')]
            if core == 'drastic_opt':
                required.append(str(folder / 'lib/libSDL2-2.0.so.0'))
        else:
            return False, '尚未核对这个独立模拟器的安装位置。'
        if check_files and not all(Path(path).is_file() for path in required):
            return False, '模拟器或核心文件未安装完整，请使用原系统设置。'
        return True, ''

    def available_choices(self, game, *, check_files=True):
        """列出原系统声明的组合与安装状态，移植游戏不提供核心切换。"""
        system = _safe_token(game.get('system', ''), '平台名称')
        node = self.systems.get(system)
        if node is None:
            raise LaunchError('原系统没有这个游戏平台：' + system)
        if system == 'ports':
            return []
        try:
            template = shlex.split(node.findtext('command', ''))
        except ValueError as exc:
            raise LaunchError('原系统启动模板格式不受支持。') from exc
        if template not in (EMULATOR_TEMPLATE, [self.launcher_path] + EMULATOR_TEMPLATE[1:]):
            return []
        result, seen = [], set()
        for emulator_node in node.findall('./emulators/emulator'):
            emulator = _safe_token(emulator_node.get('name', ''), '模拟器名称')
            for core_node in emulator_node.findall('./cores/core'):
                core = _safe_token((core_node.text or '').strip(), '核心名称')
                if (emulator, core) in seen:
                    continue
                seen.add((emulator, core))
                available, reason = self._installation_status(system, emulator, core,
                                                              check_files=check_files)
                result.append(dict(emulator=emulator, core=core, available=available, reason=reason))
        return result

    def _select_emulator(self, node, game, system, rom, core_choice=None):
        """显式选择覆盖完整组合；没有选择时保持原系统实时设置优先级。"""
        choices = []
        for emulator_node in node.findall('./emulators/emulator'):
            emulator = emulator_node.get('name', '')
            for core_node in emulator_node.findall('./cores/core'):
                choices.append((emulator, (core_node.text or '').strip(),
                                core_node.get('default', '').lower() == 'true'))
        if core_choice is not None:
            if system == 'ports':
                raise LaunchError('移植游戏不支持更换模拟器核心，请使用原系统设置。')
            if not isinstance(core_choice, dict):
                raise LaunchError('游戏核心设置无法读取，请重新选择或使用原系统设置。')
            selected = (_safe_token(core_choice.get('emulator'), '模拟器名称'),
                        _safe_token(core_choice.get('core'), '核心名称'))
            if not any(pair[:2] == selected for pair in choices):
                raise LaunchError('原系统已不支持所选核心，请重新选择或使用原系统设置。')
            return selected[0], selected[1], []
        override = self.overrides.get(system, {})
        # Live settings precede cached catalog defaults. The catalog's explicit
        # gamelist metadata remains the fallback when no live key is present.
        current = read_emulator_overrides(self.system_config_path)
        def live_value(field):
            return (current.get((system, Path(rom).name, field))
                    or current.get((system, None, field))
                    or current.get(('global', None, field)))
        cached_emulator = game.get('emulator') or override.get('emulator')
        emulator = live_value('emulator') or cached_emulator
        core = live_value('core')
        if not core and (not emulator or emulator == cached_emulator):
            core = game.get('core') or override.get('core')
        matching = [p for p in choices if (not emulator or p[0] == emulator)
                    and (not core or p[1] == core)]
        warnings = []
        if not matching and system == 'ports' and choices:
            # 移植游戏的缓存里可能把 emulator/core 记成 ports，而平台实际只有
            # portmaster；换卡重建缓存后会复现，这里回退到该平台的默认组合。
            matching = choices
            warnings.append('移植游戏核心信息已回退到默认组合。')
        if not matching:
            raise LaunchError('未找到原系统支持的模拟器/核心组合：' + system)
        selected = next((p for p in matching if p[2]), matching[0])
        if not emulator or not core:
            warnings.append('未指定完整核心组合，使用原系统列表的默认值。')
        return _safe_token(selected[0], '模拟器名称'), _safe_token(selected[1], '核心名称'), warnings

    @staticmethod
    def _netplay_args(netplay, emulator, warnings):
        """把联机选择转成原系统脚本识别的参数。

        只有 RetroArch 支持局域网联机；独立模拟器继续单独启动，并给出提示，
        避免客户以为已经在联机。地址与名称都先按白名单字符集校验。
        """
        if not netplay:
            return []
        mode = str(netplay.get('mode') or 'off')
        if mode == 'off':
            return []
        if emulator not in RETROARCH_EMULATORS:
            warnings.append('这款游戏不支持局域网联机，将单独启动。')
            return []
        if mode == 'host':
            args = ['--netplay-host']
        elif mode == 'join':
            server = str(netplay.get('server') or '')
            if not NETPLAY_SERVER.fullmatch(server):
                raise LaunchError('联机主机地址无效，请先在网络设置中重新填写。')
            args = ['--netplay-join=' + server]
        else:
            raise LaunchError('联机方式无法识别，请重新选择或先关闭联机。')
        nick = str(netplay.get('nick') or '')
        if nick:
            if not NETPLAY_NICK.fullmatch(nick):
                raise LaunchError('联机玩家名不可用：只支持字母、数字和 . _ -，最长 16 位。')
            args.append('--netplay-nick=' + nick)
        return args

    def prepare(self, game, *, check_files=True, core_choice=None, netplay=None):
        """game needs system and rom (or path); optional emulator/core.

        Validation happens before SDL is closed. check_files=False is strictly
        for local inspection/tests; run() rechecks files before starting a game.
        core_choice 为本前端的完整单游戏选择；None 完全沿用原系统设置。
        netplay 为局域网联机设置（主机/加入），只对 RetroArch 生效。
        """
        if game.get('unavailable'):
            raise LaunchError('这款游戏还没有安装到当前游戏卡。')
        system = _safe_token(game.get('system', ''), '平台名称')
        node = self.systems.get(system)
        if node is None:
            raise LaunchError('原系统没有这个游戏平台：' + system)
        try:
            template = shlex.split(node.findtext('command', ''))
        except ValueError as exc:
            raise LaunchError('原系统启动模板格式不受支持。') from exc
        stock = (template == EMULATOR_TEMPLATE
                 or template == [self.launcher_path] + EMULATOR_TEMPLATE[1:])
        if stock and system == 'ports':
            # TongNianOS 的 ports 命令就是 runemu.sh；其 ports 分支会执行 .sh。
            if not self.allow_ports:
                raise LaunchError('当前入口不允许启动移植游戏。')
            executable = self.launcher_path
            is_port = True
        elif stock:
            executable = self.launcher_path
            is_port = False
        elif template == PORT_TEMPLATE and system == 'ports' and self.allow_ports:
            executable = '/usr/bin/bash'
            is_port = True
        else:
            raise LaunchError('这个平台的启动方式尚未适配：' + system)
        rom_value = _text(game.get('rom') or game.get('path') or '', '游戏路径')
        root_value = node.findtext('path', '').strip()
        if not rom_value or not root_value:
            raise LaunchError('游戏或平台目录为空。')
        root = Path(root_value).expanduser().resolve()
        supplied = Path(rom_value).expanduser()
        rom = (supplied if supplied.is_absolute() else root / supplied).resolve()
        try:
            rom.relative_to(root)
        except ValueError as exc:
            raise LaunchError('游戏文件不在这个平台的目录内。') from exc
        # The vendor script flattens argv, then finds these markers by substring.
        if any(marker in str(rom) for marker in ('-P', '--core=', '--emulator=', '--controllers=', '--url=')):
            raise LaunchError('游戏文件名与厂商启动参数冲突，请先在原界面启动该游戏。')
        extensions = {s.lower() for s in node.findtext('extension', '').split()}
        if extensions and rom.suffix.lower() not in extensions:
            raise LaunchError('游戏文件扩展名不在原系统支持列表中。')
        if is_port and rom.suffix.lower() != '.sh':
            raise LaunchError('移植游戏入口必须是原游戏卡中的 .sh 文件。')
        if check_files and not rom.is_file():
            raise LaunchError('游戏文件不存在或游戏卡尚未挂载。')
        if check_files and not Path(executable).is_file():
            raise LaunchError('未找到原系统启动程序。')
        if not self.controllers:
            raise LaunchError('未收到原系统的手柄参数，请从原系统的应用入口进入新版界面。')
        if any(marker in self.controllers for marker in ('--core=', '--emulator=', '--controllers=', '--url=', '-P')):
            raise LaunchError('原系统传入的手柄参数包含冲突的启动选项。')
        emulator, core, warnings = self._select_emulator(node, game, system, rom, core_choice)
        if core_choice is not None:
            # 菜单显示后文件仍可能变化，显式启动前再核对一次安装状态。
            available, reason = self._installation_status(system, emulator, core,
                                                          check_files=check_files)
            if not available:
                raise LaunchError(reason)
        argv = [executable, str(rom), '-P' + system, '--core=' + core,
                '--emulator=' + emulator, '--controllers=' + self.controllers]
        argv += self._netplay_args(netplay, emulator, warnings)
        return LaunchPlan(tuple(argv), system, str(rom), emulator, core, tuple(warnings))

    def run(self, plan, before_launch, after_return, *, env=None):
        """Synchronous launch with mandatory SDL release/recreate callbacks.

        before_launch: save focus/state, close joystick/audio, textures/fonts,
        renderer/window, then SDL_Quit. after_return: reinitialize SDL/TTF/image,
        open devices, discard stale inputs, restore focus and redraw. If restore
        raises, the exception is deliberately propagated so outer entry can
        return safely to ES instead of leaving a blank UI.
        """
        if not isinstance(plan, LaunchPlan):
            raise LaunchError('需要先验证游戏启动参数。')
        if not callable(before_launch) or not callable(after_return):
            raise LaunchError('尚未接入显示释放与恢复流程。')
        if not Path(plan.rom).is_file() or not Path(plan.argv[0]).is_file():
            raise LaunchError('启动前检查失败：游戏或启动程序已不可用。')
        self.log_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S') + '-%06d' % (time.time_ns() % 1000000)
        log_path = self.log_dir / ('launch-' + stamp + '.log')
        child_env = os.environ.copy()
        if env:
            child_env.update({str(k): str(v) for k, v in env.items()})
        # The outer Python runtime may prepend PortMaster DLL paths. Using that
        # private runtime for other emulators can select incompatible libraries.
        for name in ('PYSDL2_DLL_PATH', 'PYTHONHOME', 'PYTHONPATH'):
            child_env.pop(name, None)
        released = False
        started = time.monotonic()
        returncode = -1
        error = ''
        try:
            with log_path.open('w', encoding='utf-8') as log:
                log.write(json.dumps({'system': plan.system, 'rom': plan.rom,
                                      'emulator': plan.emulator, 'core': plan.core},
                                     ensure_ascii=False) + '\n')
                log.flush()
                # Set first so even a partial SDL teardown gets a restore attempt.
                released = True
                before_launch()
                started = time.monotonic()
                try:
                    process = subprocess.Popen(list(plan.argv), shell=False,
                                               cwd=str(Path(plan.rom).parent), env=child_env,
                                               stdin=subprocess.DEVNULL, stdout=log,
                                               stderr=subprocess.STDOUT,
                                               start_new_session=True)
                except OSError as exc:
                    error = str(exc)
                    log.write('\nLaunch error: ' + error + '\n')
                else:
                    watcher = None
                    try:
                        watcher = ExitWatcher(process.pid)
                        watcher.start()
                    except Exception:
                        watcher = None
                    try:
                        returncode = process.wait()
                    finally:
                        if watcher is not None:
                            watcher.stop()
        finally:
            elapsed = time.monotonic() - started
            if released:
                try:
                    after_return()
                except Exception as exc:
                    raise DisplayRestoreError('游戏结束后显示恢复失败，需要返回原系统。') from exc
        return LaunchResult(returncode, elapsed, str(log_path), error)


Launcher = GameLauncher
