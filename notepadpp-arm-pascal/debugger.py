"""OpenOCD transport and the subset of GDB/MI used by the workspace."""
import ast
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import queue
import re
import socket
import subprocess
import threading

from project import ROOT, SourceMap, get_target, swd_speed

PLUGINS = Path(r'C:\ST\STM32CubeIDE_2.1.0\STM32CubeIDE\plugins')
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
# CubeProgrammer can write OEM block bytes to a redirected Windows console.
CUBE_PROGRESS = re.compile(rb'^[ \t]*(?:[\xb0-\xb2\xdb]|\xe2\x96[\x80-\x9f])+'
                           rb'[ \t]+(100|[0-9]{1,2})%[ \t]*$', re.MULTILINE)
# OpenOCD flash drivers and ST device signatures. IDCODE identifies a family,
# so matching the size still cannot distinguish all package variants.
SIGNATURES = {
    'STM32G030F6': ('g0x', 0x466, 0x40015800, 0x1FFF75E0),
    'STM32G031F8': ('g0x', 0x466, 0x40015800, 0x1FFF75E0),
    'STM32C011F6': ('c0x', 0x443, 0x40015800, 0x1FFF75A0),
    'STM32F103RB': ('f1x', 0x410, 0xE0042000, 0x1FFFF7E0),
    'STM32F401CC': ('f4x', 0x423, 0xE0042000, 0x1FFF7A22),
    'STM32F401RC': ('f4x', 0x423, 0xE0042000, 0x1FFF7A22),
    'STM32F401RE': ('f4x', 0x433, 0xE0042000, 0x1FFF7A22),
    'STM32F405RG': ('f4x', 0x413, 0xE0042000, 0x1FFF7A22),
    'STM32F407VG': ('f4x', 0x413, 0xE0042000, 0x1FFF7A22),
    'STM32F767ZI': ('f7x', 0x451, 0xE0042000, 0x1FF0F442),
    'STM32H743VI': ('h7x', 0x450, 0x5C001000, 0x1FF1E880),
    'STM32H750VB': ('h7x', 0x450, 0x5C001000, 0x1FF1E880),
    'STM32H723ZG': ('h7x', 0x483, 0x5C001000, 0x1FF1E880),
}


def tools(path, config):
    settings = config.get('tools', {})
    def find(key, pattern):
        if settings.get(key):
            return (path.parent/settings[key]).resolve(strict=True)
        candidates = sorted(PLUGINS.glob(pattern))
        if not candidates:
            raise RuntimeError(f'Tool {key} missing. Set tools.{key} in arm-pascal.json.')
        return candidates[-1]
    return (find('openocd', '*externaltools.openocd.win32*/tools/bin/openocd.exe'),
            find('openocdScripts', '*mcu.debug.openocd_*/resources/openocd/st_scripts'),
            find('armGnuBin', '*externaltools.gnu-tools-for-stm32.*/tools/bin')/'arm-none-eabi-gdb.exe')


def openocd_args(exe, scripts, config, port=None):
    target = get_target(config['target'])
    family, device, idcode, size = SIGNATURES[target.name]
    debug = config.get('debug', {})
    args = [str(exe), '-s', str(scripts)]
    commands = ['bindto 127.0.0.1', f'gdb_port {port or "disabled"}',
                'tcl_port disabled', 'telnet_port disabled']
    if target.name == 'STM32G030F6':
        commands.append('set WORKAREASIZE 0x800')
    if target.name == 'STM32H743VI':
        commands.append('set DUAL_BANK 1')
    if family == 'h7x':
        commands.append('set AP_NUM 0')
    speed = swd_speed(config)
    if type(speed) is not int or not 100 <= speed <= 10000:
        raise ValueError('Invalid SWD speed.')
    commands += [f'set CLOCK_FREQ {speed}', 'source [find interface/stlink-dap.cfg]',
                 'transport select dapdirect_swd']
    serial = debug.get('serial', '')
    if serial:
        if not re.fullmatch('[A-Za-z0-9]+', serial, re.ASCII):
            raise ValueError('Invalid ST-Link serial.')
        commands.append('adapter serial ' + serial)
    commands.extend((f'set CONNECT_UNDER_RESET {int(debug.get("connectUnderReset", False))}',
                     f'source [find target/stm32{family}.cfg]', f'adapter speed {speed}',
                     'reset_config srst_only srst_nogate connect_assert_srst'
                     if debug.get('connectUnderReset') else 'reset_config none'))
    commands.append(f'proc apc_check_target {{}} {{ '
                    f'set id [expr {{[mrw {idcode:#x}] & 0xfff}}]; '
                    f'set kb [mrh {size:#x}]; '
                    f'if {{$id != {device:#x} || $kb != {target.flash_bytes//1024}}} '
                    f'{{error "Expected {target.name} ({device:#x}, {target.flash_bytes//1024} KiB); read ID $id and $kb KiB"}} '
                    '}')
    for command in commands:
        args.extend(('-c', command))
    return args


@contextmanager
def probe_lock(mini=False):
    with lock_probe_file(ROOT/'build'/'notepadpp'/'probe.lock'):
        if mini:
            with lock_probe_file(ROOT/'build'/'mini-h743-hardware'/'swd.lock'):
                yield
        else:
            yield


@contextmanager
def lock_probe_file(path):
    import msvcrt
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        handle.seek(0)
        if not handle.read(1):
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError('Another ArmPascal workspace is already using ST-Link.') from exc
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def flash(path, config, image, log):
    check_flash_address(config, image)
    if 'miniH743' in config:
        return flash_mini_h743(path, config, image, log)
    exe, scripts, _ = tools(path, config)
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*\.elf', image.name):
        raise ValueError('Invalid firmware filename.')
    args = openocd_args(exe, scripts, config)
    args += ['-c', 'init; reset halt; apc_check_target',
             '-c', f'program {image.name} verify reset exit']
    with probe_lock():
        result = subprocess.run(args, cwd=image.parent, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding='utf-8',
                                errors='replace', timeout=120, creationflags=NO_WINDOW)
    for line in result.stdout.splitlines():
        log(line)
    if result.returncode or 'Verified OK' not in result.stdout:
        raise RuntimeError('Flash could not be verified. See OpenOCD output above.')


def cube_programmer(path, config):
    setting = config.get('tools', {}).get('cubeProgrammer')
    if setting:
        return (path.parent/setting).resolve(strict=True)
    installed = Path(r'C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe')
    candidates = [installed, *sorted(PLUGINS.glob('*cubeprogrammer.win32*/tools/bin/STM32_Programmer_CLI.exe'),
                                    reverse=True)]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise RuntimeError('Install STM32CubeProgrammer or set tools.cubeProgrammer in arm-pascal.json.')


def cube_run(exe, args, folder, log, timeout=30):
    result = subprocess.run([str(exe), *map(str, args)], cwd=folder, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=timeout, creationflags=NO_WINDOW)
    raw = result.stdout.replace(b'\r\n', b'\n').replace(b'\r', b'\n')
    output = CUBE_PROGRESS.sub(rb'  \1%', raw).decode('utf-8', errors='replace')
    for line in output.splitlines():
        log(line)
    if result.returncode:
        raise RuntimeError('STM32CubeProgrammer stopped with an error. See the output above.')
    return output


def cube_probes(exe, folder, log):
    listing = cube_run(exe, ['-l', 'stlink'], folder, log)
    serials = re.findall(r'^[ \t]*ST-LINK SN[ \t]*:[ \t]*([A-Za-z0-9]+)[ \t]*$', listing, re.M)
    return list(dict.fromkeys(serials))


def select_mini_probe(exe, folder, config, log):
    serials = cube_probes(exe, folder, log)
    if not serials:
        raise RuntimeError('No ST-Link detected. Connect the programmer and check target power.')
    requested = config.get('debug', {}).get('serial', '')
    if not requested and len(serials) == 1:
        return serials[0]
    for serial in serials:
        if serial.upper() == requested.upper():
            return serial
    raise RuntimeError(f'Select the connected {config["target"]} ST-Link serial in Settings.')


def flash_mini_h743(path, config, image, log):
    report = json.loads((image.parent/'build-result.json').read_text(encoding='utf-8'))
    payload = image.with_suffix('.bin')
    binary = payload.read_bytes()
    project = path.parent.name
    limit = {'03-LCD_Test': 0x20000, '10-FLASH_EraseProgram': 0x40000}.get(
        project, get_target(config['target']).flash_bytes)
    if (report.get('scope') != 'MiniSTM32H743 native Pascal' or
            report.get('variant') != config['miniH743'].get('variant', project) or
            not 8 <= len(binary) <= limit or hashlib.sha256(binary).hexdigest() != report.get('sha256')):
        raise RuntimeError('Firmware does not match the selected MiniSTM32H743 build.')
    exe = cube_programmer(path, config)
    debug = config.get('debug', {})
    with probe_lock(mini=True):
        serial = select_mini_probe(exe, image.parent, config, log)
        mode = 'UR' if debug.get('connectUnderReset', False) else 'HotPlug'
        connection = ['-c', 'port=SWD', 'sn='+serial, f'freq={swd_speed(config)}', 'mode='+mode]
        if mode == 'UR':
            connection.append('reset=HWrst')
        identity = cube_run(exe, [*connection, '-r32', '0x5C001000', '0x4'], image.parent, log)
        family = SIGNATURES[config['target']][1]
        kib = get_target(config['target']).flash_bytes//1024
        capacity = rf'(?:{kib}\s+KBytes|{kib//1024}\s+MBytes)' if kib >= 1024 else rf'{kib}\s+KBytes'
        if (not re.search(rf'Device ID\s*:\s*{family:#x}\b', identity, re.I) or
                not re.search(rf'NVM size\s*:\s*{capacity}\b', identity, re.I)):
            raise RuntimeError(f'Expected {config["target"]} with {kib} KiB internal Flash.')
        programmed = cube_run(exe, [*connection, '-halt', '-d', payload, '0x08000000', '-v', '-rst'],
                              image.parent, log, timeout=120)
        if 'Download verified successfully' not in programmed:
            raise RuntimeError('CubeProgrammer did not confirm the Flash verification.')


def check_flash_address(config, image):
    if 'miniH743' in config:
        result = json.loads((image.parent/'build-result.json').read_text(encoding='utf-8'))
        if int(result['flashBase'], 0) != get_target(config['target']).flash_base:
            raise RuntimeError('External QSPI images build successfully and need the board-specific QSPI loader.')


def mi_arg(text):
    return json.dumps(text, ensure_ascii=False)


class MIParser:
    tokens = re.compile(r'"(?:[^"\\]|\\.)*"|[\w-]+|[^\s]')

    def __init__(self, value):
        self.items = self.tokens.findall(value)
        self.pos = 0

    def pop(self):
        value = self.items[self.pos]
        self.pos += 1
        return value

    def peek(self):
        return self.items[self.pos] if self.pos < len(self.items) else None

    def pair(self):
        key = self.pop()
        if self.pop() != '=':
            raise ValueError('Invalid MI result.')
        return key, self.value()

    def collection(self, end, read):
        items = []
        while self.peek() != end:
            items.append(read())
            if self.peek() != ',':
                break
            self.pop()
        if self.pop() != end:
            raise ValueError('Unterminated MI result.')
        return items

    def value(self):
        value = self.pop()
        if value == '{':
            return dict(self.collection('}', self.pair))
        if value == '[':
            def read_item():
                if self.items[self.pos+1:self.pos+2] == ['=']:
                    key, item = self.pair()
                    return {key: item}
                return self.value()
            return self.collection(']', read_item)
        if value.startswith('"'):
            decoded = ast.literal_eval(value)
            if re.search(r'\\[0-7]{3}', value):
                try:
                    return decoded.encode('latin1').decode('utf-8')
                except (UnicodeEncodeError, UnicodeDecodeError):
                    pass
            return decoded
        return value

    def payload(self):
        result = {}
        while self.peek() == ',':
            self.pop()
            key, value = self.pair()
            result[key] = value
        return result


class Gdb:
    def __init__(self, executable, image, log, event):
        self.log = log
        self.event = event
        self.token = 0
        self.replies = queue.Queue()
        self.process = subprocess.Popen([str(executable), '-nx', '-q', '--interpreter=mi2', image.name],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, cwd=image.parent, text=True,
                                        encoding='utf-8', errors='replace', creationflags=NO_WINDOW)
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        try:
            for line in self.process.stdout:
                line = line.strip()
                try:
                    if line[:1] in ('~', '@', '&'):
                        self.log(MIParser(line[1:]).value().rstrip('\r\n'))
                        continue
                    record = re.match(r'^(\d*)([\^*=])([\w-]+)(.*)$', line)
                    if record:
                        token, kind, status, rest = record.groups()
                        data = MIParser(rest).payload()
                        if kind == '^':
                            self.replies.put((token, status, data))
                        elif kind == '*':
                            self.event(status, data)
                    elif line and line != '(gdb)':
                        self.log(line)
                except (ValueError, SyntaxError, IndexError) as exc:
                    self.log(f'Invalid GDB/MI record: {exc}: {line}')
        finally:
            self.replies.put(('', 'closed', {}))
            self.event('closed', {})

    def command(self, value, timeout=20):
        self.token += 1
        token = str(self.token)
        self.process.stdin.write(token + value + '\n')
        self.process.stdin.flush()
        try:
            response, status, data = self.replies.get(timeout=timeout)
        except queue.Empty as exc:
            raise RuntimeError('GDB did not respond: ' + value) from exc
        if status == 'closed' or response != token:
            raise RuntimeError('GDB connection closed or out of sequence.')
        if status == 'error':
            raise RuntimeError(data.get('msg', value))
        return data

    def console(self, command, timeout=20):
        return self.command('-interpreter-exec console ' + mi_arg(command), timeout)

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
        self.process.wait(timeout=5)
        self.process.stdin.close()
        self.process.stdout.close()


class DebugSession:
    def __init__(self, path, config, image, log, event, program):
        check_flash_address(config, image)
        self.gdb = None
        self.server = None
        self.lock = None
        self.source = SourceMap(image.parent)
        self.breakpoints = {}
        try:
            exe, scripts, gdb = tools(path, config)
            mini = 'miniH743' in config
            lock = probe_lock(mini=mini)
            lock.__enter__()
            self.lock = lock
            if mini:
                serial = select_mini_probe(cube_programmer(path, config), image.parent, config, log)
                config = dict(config, debug=dict(config.get('debug', {}), serial=serial))
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            args = openocd_args(exe, scripts, config, port)
            args += ['-c', 'init; halt; wait_halt 3000; apc_check_target; echo ARM_PASCAL_READY']
            self.server = subprocess.Popen(args, cwd=image.parent, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, text=True, encoding='utf-8',
                                           errors='replace', creationflags=NO_WINDOW)
            ready = queue.Queue()
            def read_server():
                for line in self.server.stdout:
                    log(line.rstrip())
                    if line.strip() == 'ARM_PASCAL_READY':
                        ready.put(True)
                ready.put(False)
            threading.Thread(target=read_server, daemon=True).start()
            try:
                available = ready.get(timeout=15)
            except queue.Empty:
                available = False
            if not available:
                raise RuntimeError('OpenOCD could not connect to the configured STM32.')
            self.gdb = Gdb(gdb, image, log, event)
            self.gdb.command('-gdb-set mi-async on')
            self.gdb.command(f'-target-select extended-remote 127.0.0.1:{port}')
            self.gdb.console('monitor apc_check_target')
            if program:
                self.gdb.console('monitor reset halt')
                self.gdb.command('-target-download', timeout=120)
            self.gdb.console(f'monitor verify_image {image.name}', timeout=120)
            if program:
                self.gdb.console('monitor reset halt')
                entry = config.get('debug', {}).get('entryPoint', 'PASCALMAIN')
                self.gdb.command('-break-insert -t -h ' + mi_arg(entry))
                self.gdb.command('-exec-continue')
        except BaseException:
            self.close()
            raise

    def toggle_breakpoint(self, file, line):
        key = (file, line)
        if key in self.breakpoints:
            self.gdb.command('-break-delete ' + self.breakpoints[key])
            del self.breakpoints[key]
            return 'Breakpoint removed'
        self.source.index(self.gdb, file)
        if self.source.maps and file in self.source.inputs and key not in self.source.reverse:
            raise RuntimeError('There is no executable instruction mapped to this Pascal line.')
        addresses = self.source.reverse.get(key)
        location = f'*{min(addresses):#x}' if addresses else f'{file.as_posix()}:{line}'
        result = self.gdb.command('-break-insert -h ' + mi_arg(location))
        self.breakpoints[key] = result['bkpt']['number']
        return f'Breakpoint {self.breakpoints[key]} added'

    def close(self):
        try:
            if self.gdb is not None:
                self.gdb.close()
        finally:
            try:
                if self.server is not None:
                    if self.server.poll() is None:
                        self.server.terminate()
                    self.server.wait(timeout=5)
                    self.server.stdout.close()
            finally:
                if self.lock is not None:
                    self.lock.__exit__(None, None, None)
                    self.lock = None
