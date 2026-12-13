"""Build and deploy the Unicode x64 Notepad++ plugin."""
import argparse
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE.parent
BUILD = ROOT/'build'/'notepadpp-plugin'
INSTALLED = Path(r'C:\Program Files\Notepad++\notepad++.exe')
PORTABLE = BUILD/'portable'


def verify_x64(file):
    with file.open('rb') as binary:
        if binary.read(2) != b'MZ':
            raise ValueError(f'Invalid Windows executable: {file}')
        binary.seek(0x3C)
        binary.seek(struct.unpack('<I', binary.read(4))[0])
        if binary.read(6) != b'PE\x00\x00\x64\x86':
            raise ValueError(f'This plugin build requires x64 Notepad++: {file}')


def compile_plugin():
    env = os.environ.copy()
    if not shutil.which('cl.exe'):
        installer = Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'))
        vswhere = installer/'Microsoft Visual Studio'/'Installer'/'vswhere.exe'
        install = subprocess.check_output(
            [str(vswhere), '-latest', '-products', '*',
             '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
             '-property', 'installationPath', '-utf8'], encoding='utf-8').strip()
        if not install:
            raise RuntimeError('Visual Studio Build Tools with Desktop C++ are required.')
        vcvars = Path(install)/'VC'/'Auxiliary'/'Build'/'vcvars64.bat'
        listing = subprocess.check_output(f'cmd.exe /d /s /c ""{vcvars}" >nul && set"',
                                          text=True, errors='strict')
        env = dict(item.split('=', 1) for item in listing.splitlines() if '=' in item and item[0] != '=')
    build = BUILD/'native'
    generator = 'Ninja' if shutil.which('ninja.exe', path=env.get('Path', env.get('PATH'))) else 'NMake Makefiles'
    subprocess.run(['cmake', '-S', str(SOURCE), '-B', str(build), '-G', generator,
                    '-DCMAKE_BUILD_TYPE=Release'], check=True, env=env)
    subprocess.run(['cmake', '--build', str(build)], check=True, env=env)
    dll = build/'ArmPascal.dll'
    verify_x64(dll)
    return dll


def install(dll, executable):
    verify_x64(executable)
    folder = executable.parent/'plugins'/'ArmPascal'
    folder.mkdir(parents=True, exist_ok=True)
    plugin = folder/'ArmPascal.dll'
    config = folder/'ArmPascal.ini'
    if plugin.exists() and plugin.read_bytes() != dll.read_bytes():
        # A loaded DLL cannot be replaced. Keep the existing installation intact.
        temp = folder/'ArmPascal.dll.install'
        try:
            shutil.copyfile(dll, temp)
            temp.replace(plugin)
        finally:
            temp.unlink(missing_ok=True)
    elif not plugin.exists():
        shutil.copyfile(dll, plugin)
    config.write_text(f'[ArmPascal]\nRepository={ROOT}\nPython={Path(sys.executable)}\n',
                      encoding='utf-16')
    print(plugin)


def check_tk():
    import tkinter
    try:
        root = tkinter.Tk()
        root.destroy()
    except tkinter.TclError:
        # Some Windows environments allow Python to read its installed scripts
        # while Tcl cannot open them there. Keep a local copy of that same runtime.
        original = Path(sys.base_prefix)/'tcl'
        local = BUILD/'tcl'
        for component in ('tcl8.6', 'tk8.6'):
            if not (local/component).exists():
                shutil.copytree(original/component, local/component)
        env = dict(os.environ, TCL_LIBRARY=str(local/'tcl8.6'), TK_LIBRARY=str(local/'tk8.6'))
        subprocess.run([sys.executable, '-c', 'from tkinter import Tk; Tk().destroy()'], env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--install', action='store_true', help='Install into the supplied Notepad++.')
    mode.add_argument('--portable', action='store_true', help='Install into an isolated copy.')
    parser.add_argument('--notepad', type=Path, default=INSTALLED)
    parser.add_argument('--launch', action='store_true', help='Start the installed copy.')
    options = parser.parse_args()
    if options.launch and not (options.install or options.portable):
        parser.error('--launch requires --install or --portable')
    try:
        if options.install or options.portable:
            check_tk()
        dll = compile_plugin()
        executable = options.notepad.resolve()
        if options.portable:
            verify_x64(executable)
            PORTABLE.mkdir(parents=True, exist_ok=True)
            copy = PORTABLE/executable.name
            if not copy.exists():
                shutil.copy2(executable, copy)
            for name in ('langs.model.xml', 'stylers.model.xml'):
                path = executable.parent/name
                if path.is_file() and not (PORTABLE/name).exists():
                    shutil.copy2(path, PORTABLE/name)
            (PORTABLE/'doLocalConf.xml').touch()
            executable = copy
        if options.install or options.portable:
            install(dll, executable)
        if options.launch:
            subprocess.Popen([str(executable), '-multiInst', '-nosession'], cwd=executable.parent)
    except (OSError, ValueError, RuntimeError, ImportError, subprocess.CalledProcessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(dll)
    return 0


if __name__ == '__main__':
    sys.exit(main())
