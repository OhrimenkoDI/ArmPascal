"""Reproduce the Windows editor, compiler, DWARF and OpenOCD integration checks."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tkinter as tk

from bridge import Editor
from debugger import Gdb, MIParser, SIGNATURES, cube_run, mi_arg, openocd_args, tools
from project import ROOT, TARGETS, SourceMap, build, diagnostic, load, output_dir
from workspace import ProjectDialog, Workspace


def new_project(parent, target, name):
    root = tk.Tk()
    root.withdraw()
    try:
        ui = Workspace(root, Editor(0))
        wizard = ProjectDialog(ui, True)
        for key, value in {'parent': parent, 'target': target, 'name': name}.items():
            wizard.fields[key].set(str(value))
        wizard.apply()
        assert ui.project and ui.project.is_file()
        assert ui.profile.get() == 'debug' and load(ui.project)['target'] == target
        dialog = ProjectDialog(ui, False)
        dialog.fields['profile'].set('release')
        dialog.fields['defines'].set('EDITOR_TEST')
        dialog.apply()
        assert ui.profile.get() == 'release' and load(ui.project)['defines'] == ['EDITOR_TEST']
        return ui.project
    finally:
        root.destroy()


def real_gdb(project, image):
    mappings = SourceMap(image.parent)
    config = load(project)
    gdb = Gdb(tools(project, config)[2], image, lambda _: None, lambda *_: None)
    try:
        mappings.index(gdb)
        source = project.parent/config['source']
        addresses = mappings.reverse[source, 9]
        assert all(0x08000000 <= address < 0x08200000 for address in addresses)
        location = f'*{min(addresses):#x}'
        point = gdb.command('-break-insert ' + mi_arg(location))['bkpt']
        assert int(point['addr'], 16) in addresses
        file, line, _ = mappings.location(point.get('fullname') or point['file'], int(point['line']))
        assert (file, line) == (source, 9)
        gdb.command('-break-delete ' + point['number'])
    finally:
        gdb.close()


def run_arm_checks(project, config):
    sys.path.insert(0, str(ROOT/'tests'))
    from arm_emulator import execute_target
    expected_types = json.loads((ROOT/'reports'/'type-tests.json').read_text(encoding='utf-8'))
    target = TARGETS[config['target']]
    for profile in ('debug', 'release'):
        for name, count, marker, expected in (
                ('TypeProbe', 55, 0x600D0002, expected_types['profiles']['release']['values']),
                ('CpuMmioProbe', 2, 0x600D0020, [0x12345678, 0x87654321])):
            output = output_dir(project, config, profile)/'machine-check'/name
            source = ROOT/'tests'/'fixtures'/(name+'.mpas')
            build(project, dict(config, source=str(source)), profile, output, lambda _: None)
            actual, stats = execute_target(output, name, count, marker, target)
            assert actual == expected, (target.name, profile, name, actual)
            if name == 'CpuMmioProbe':
                assert [(item['operation'], item['bytes']) for item in stats['mmio']] == [
                    ('write', 4), ('read', 4), ('write', 4), ('read', 4)]
    print(f'{target.name}: ARM arithmetic/type oracle and MMIO order/width passed in Debug and Release')


def wait_for(check, description, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = check()
        if result:
            return result
        time.sleep(0.1)
    raise AssertionError(f'Timed out waiting for {description}')


class Win32:
    def __init__(self):
        self.api = ctypes.windll.user32
        self.callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self.api.EnumWindows.argtypes = self.callback, wintypes.LPARAM
        self.api.EnumChildWindows.argtypes = wintypes.HWND, self.callback, wintypes.LPARAM
        for name in ('GetMenu', 'GetSubMenu'):
            function = getattr(self.api, name)
            function.restype = wintypes.HMENU
            function.argtypes = (wintypes.HWND,) if name == 'GetMenu' else (wintypes.HMENU, ctypes.c_int)
        self.api.GetMenuItemCount.argtypes = (wintypes.HMENU,)
        self.api.GetMenuItemID.argtypes = wintypes.HMENU, ctypes.c_int
        self.api.GetMenuStringW.argtypes = wintypes.HMENU, wintypes.UINT, wintypes.LPWSTR, ctypes.c_int, wintypes.UINT
        self.api.GetWindowThreadProcessId.argtypes = wintypes.HWND, ctypes.POINTER(wintypes.DWORD)
        self.api.GetParent.argtypes = (wintypes.HWND,)
        self.api.GetParent.restype = wintypes.HWND
        self.api.GetDlgCtrlID.argtypes = (wintypes.HWND,)
        self.api.GetClassNameW.argtypes = wintypes.HWND, wintypes.LPWSTR, ctypes.c_int
        self.api.IsWindowVisible.argtypes = (wintypes.HWND,)
        self.api.SendMessageW.argtypes = wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        self.api.SendMessageW.restype = wintypes.LPARAM
        self.api.PostMessageW.argtypes = self.api.SendMessageW.argtypes

    def find(self, class_name, pid=None, parent=None, control=None, exclude=()):
        found = []
        @self.callback
        def visit(hwnd, _):
            name, owner = ctypes.create_unicode_buffer(256), wintypes.DWORD()
            self.api.GetClassNameW(hwnd, name, len(name))
            self.api.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if name.value == class_name and (pid is None or pid == owner.value) and hwnd not in exclude:
                if (control is None or control == self.api.GetDlgCtrlID(hwnd)) and self.api.IsWindowVisible(hwnd):
                    found.append(hwnd)
            return True
        if parent:
            self.api.EnumChildWindows(parent, visit, 0)
        else:
            self.api.EnumWindows(visit, 0)
        return found[0] if found else None

    def command(self, hwnd, parts):
        menu = self.api.GetMenu(hwnd)
        for part in parts:
            for index in range(self.api.GetMenuItemCount(menu)):
                text = ctypes.create_unicode_buffer(256)
                self.api.GetMenuStringW(menu, index, text, len(text), 0x400)
                if text.value.split('\t', 1)[0].replace('&', '') == part:
                    command_id = self.api.GetMenuItemID(menu, index)
                    menu = self.api.GetSubMenu(menu, index)
                    break
            else:
                raise AssertionError(f'Menu item not found: {part}')
        self.api.PostMessageW(hwnd, 0x111, command_id, 0)

    def plugin_command(self, hwnd, command):
        menu = self.api.GetMenu(hwnd)
        for index in range(self.api.GetMenuItemCount(menu)):
            submenu = self.api.GetSubMenu(menu, index)
            for entry in range(self.api.GetMenuItemCount(submenu)):
                name = ctypes.create_unicode_buffer(256)
                self.api.GetMenuStringW(submenu, entry, name, len(name), 0x400)
                if name.value.replace('&', '') == 'ArmPascal':
                    self.api.GetMenuStringW(menu, index, name, len(name), 0x400)
                    self.command(hwnd, [name.value.replace('&', ''), 'ArmPascal', command])
                    return
        raise AssertionError('The ArmPascal plugin menu was not found.')

    def line(self, hwnd, index):
        size = self.api.SendMessageW(hwnd, 0x18A, index, 0)
        text = ctypes.create_unicode_buffer(size+1)
        self.api.SendMessageW(hwnd, 0x189, index, ctypes.addressof(text))
        return text.value


def notepad_smoke(executable, project):
    source = project.parent/load(project)['source']
    broken = source.with_name('Broken.mpas')
    broken.write_bytes(b'program Broken;\r\nvar ErrorValue: LongWord;\r\nbegin\r\n'
                       b'  ErrorValue := UndefinedPascalVariable;\r\nend.\r\n')
    config = load(project)
    config.update(source=broken.name, profile='debug')
    from project import save
    save(project, config)
    win = Win32()
    existing = []
    while current := win.find('Notepad++', exclude=existing):
        existing.append(current)
    process = subprocess.Popen([str(executable), '-multiInst', '-nosession', str(source)], cwd=executable.parent)
    hwnd = None
    try:
        hwnd = wait_for(lambda: win.find('Notepad++', pid=process.pid, exclude=existing), 'isolated Notepad++')
        wait_for(lambda: win.api.GetMenu(hwnd), 'Notepad++ menu')
        view = wait_for(lambda: win.find('Scintilla', parent=hwnd), 'source editor')
        win.api.SendMessageW(view, 2025, 0, 0)
        win.api.SendMessageW(view, 0x0102, ord(' '), 1)
        win.command(hwnd, ['Plugins', 'ArmPascal', 'Build project'])
        listing = wait_for(lambda: win.find('ListBox', parent=hwnd, control=401), 'docked ArmPascal Output')
        def broken_row():
            for index in range(win.api.SendMessageW(listing, 0x18B, 0, 0)):
                line = win.line(listing, index)
                if 'Broken.mpas(4,' in line and 'UndefinedPascalVariable' in line:
                    return index + 1
            return 0
        try:
            row = wait_for(broken_row, 'original Pascal diagnostic', timeout=12) - 1
        except AssertionError as exc:
            messages = [win.line(listing, index) for index in range(win.api.SendMessageW(listing, 0x18B, 0, 0))]
            raise AssertionError(f'{exc}: {messages[-18:]}') from None
        assert source.read_bytes().startswith(b' program '), 'Notepad++ did not save its edited project file'
        win.api.SendMessageW(listing, 0x186, row, 0)
        win.api.SendMessageW(win.api.GetParent(listing), 0x111, (2 << 16) | 401, listing)
        editor = win.find('Scintilla', parent=hwnd)
        assert editor
        position = win.api.SendMessageW(editor, 2008, 0, 0)
        assert win.api.SendMessageW(editor, 2166, position, 0) == 3
        assert win.api.SendMessageW(editor, 2129, position, 0) == 16
        def title_has_file():
            text = ctypes.create_unicode_buffer(2048)
            win.api.SendMessageW(hwnd, 0x000D, len(text), ctypes.addressof(text))
            return 'Broken.mpas' in text.value
        assert title_has_file()
        save(project, dict(config, source=source.name))
        win.command(hwnd, ['Plugins', 'ArmPascal', 'Build project'])
        wait_for(lambda: (output_dir(project, config, 'debug')/'build-result.json').is_file(),
                 'successful build from the Notepad++ menu')
    finally:
        if hwnd:
            win.api.PostMessageW(hwnd, 0x10, 0, 0)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=5)


def check_cube_progress():
    status = 'Error: проверка 50%'.encode('utf-8')
    raw = (b'Download in Progress:\r\n' + b'\xb1'*50 + b' 0%\r' + b'\xdb'*50 + b' 100%\r\n' +
           b'Read progress:\r\n' + '\u2588\u2591'.encode('utf-8')*25 + b' 50%\r\n' +
           b'Download verified successfully\r\n' + status + b'\r\n')
    lines = []
    output = cube_run(sys.executable, ['-c', f'import sys; sys.stdout.buffer.write({raw!r})'], ROOT, lines.append)
    assert lines == ['Download in Progress:', '  0%', '  100%', 'Read progress:', '  50%',
                     'Download verified successfully', status.decode('utf-8')], lines
    assert output == '\n'.join(lines)+'\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--notepad', type=Path)
    parser.add_argument('--machine', action='store_true', help='Execute ARM probes with Unicorn.')
    args = parser.parse_args()
    tcl = ROOT/'build'/'notepadpp-plugin'/'tcl'
    if tcl.is_dir():
        os.environ.setdefault('TCL_LIBRARY', str(tcl/'tcl8.6'))
        os.environ.setdefault('TK_LIBRARY', str(tcl/'tk8.6'))
    assert MIParser(',stack=[frame={level="0",func="Pascal"}]').payload() == {
        'stack': [{'frame': {'level': '0', 'func': 'Pascal'}}]}
    assert set(SIGNATURES) == set(TARGETS)
    check_cube_progress()
    print('CubeProgrammer: OEM and UTF-8 progress rendered as plain percentages')
    # Keep this isolated run for inspection, including Notepad++'s diagnostics.
    folder = Path(tempfile.mkdtemp(prefix='Notepad test ', dir=ROOT/'build'))
    for name, target in [('EditorG0', 'STM32G030F6'), ('EditorH7', 'STM32H743VI')]:
        path = new_project(folder, target, name)
        config = load(path)
        source = path.parent/config['source']
        assert source.read_bytes().count(b'\r\n') == 10
        for profile in ('debug', 'release'):
            output = output_dir(path, config, profile)
            image = build(path, config, profile, output, lambda _: None)
            assert image.is_file()
        real_gdb(path, output_dir(path, config, 'debug')/(name+'.elf'))
        assert diagnostic(f'{source}(8,3) Error: test', source.parent) == (source, 8, 3)
        print(f'{target}: project wizard, settings, Debug/Release and original-source GDB breakpoint OK')
        if args.machine:
            run_arm_checks(path, config)
    openocd, scripts, _ = tools(path, config)
    for part in TARGETS:
        for port in (None, 44444):
            options = openocd_args(openocd, scripts, dict(config, target=part), port)
            process = subprocess.run([*options, '-c', 'echo ARM_PASCAL_CONFIG_OK; shutdown'],
                                     capture_output=True, timeout=10)
            assert b'ARM_PASCAL_CONFIG_OK' in process.stderr+process.stdout, (
                part, process.stdout, process.stderr)
    print(f'OpenOCD: Flash and GDB configurations parsed for all {len(TARGETS)} targets (without SWD access)')
    native = ROOT/'arm-pascal.json'
    config = load(native)
    image = build(native, config, 'debug', output_dir(native, config, 'debug'), lambda _: None)
    assert image.is_file() and image.parent != (ROOT/config['output']).resolve()
    print('Existing native VS Code project built to an isolated Notepad++ output')
    if args.notepad:
        notepad_smoke(args.notepad.resolve(), path)
        print('Notepad++: project file saving, menu build, docked diagnostics and source navigation OK')
    return 0


if __name__ == '__main__':
    sys.exit(main())
