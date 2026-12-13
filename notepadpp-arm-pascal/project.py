"""Editor-independent workspace support for the ArmPascal CLI."""
import hashlib
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from compat.frontend import compiler_location
from compat.libraries import LIBRARY_IDS
from compat.preprocessor import source_location
from compat.targets import TARGETS, get_target

MANIFEST = 'arm-pascal.json'
DIAGNOSTIC = re.compile(r'^(.+)\((\d+)(?:,(\d+))?\)\s*:?[ \t]*(.+)$')
IDENTIFIER = re.compile(r'[A-Za-z][A-Za-z0-9_]*', re.ASCII)


def swd_speed(config):
    return config.get('debug', {}).get('speedKHz', 240 if 'miniH743' in config else 1000)


def find_project(file):
    if not file:
        return None
    path = Path(file).resolve()
    return next((folder/MANIFEST for folder in path.parents
                 if (folder/MANIFEST).is_file()), None)


def save(path, config):
    path = Path(path).resolve()
    validate(path, config)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w',
                                     encoding='utf-8', newline='\n') as handle:
        tmp = Path(handle.name)
        try:
            json.dump(config, handle, indent=2, ensure_ascii=False)
            handle.write('\n')
            handle.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def load(path):
    path = Path(path).resolve()
    config = json.loads(path.read_text(encoding='utf-8-sig'))
    validate(path, config)
    return config


def validate(path, config):
    if not isinstance(config, dict) or config.get('version') != 1:
        raise ValueError('Expected an ArmPascal version 1 project.')
    if not IDENTIFIER.fullmatch(config.get('name', '')):
        raise ValueError('The project name must be an ASCII Pascal identifier.')
    target = get_target(config.get('target'))
    if not isinstance(config.get('source'), str) or not config['source'].strip():
        raise ValueError('Set the main source file.')
    if (path.parent/config['source']).resolve().suffix.lower() not in ('.pp', '.pas', '.mpas', '.lpr', '.mppar'):
        raise ValueError('The main source must be a Pascal program or .mppar.')
    if config.get('profile', 'debug') not in ('debug', 'release'):
        raise ValueError('Select Debug or Release.')
    if config.get('fpu', 'auto') not in ('auto', 'soft', 'hardware'):
        raise ValueError('Invalid FPU mode.')
    if config.get('fpu') == 'hardware' and target.hardware_fpu == 'SOFT':
        raise ValueError(f'{target.name} has no hardware FPU.')
    if config.get('rtlProfile', 'compact') not in ('compact', 'full'):
        raise ValueError('Invalid RTL profile.')
    if config.get('rtlProfile') == 'full' and target.name != 'STM32G030F6':
        raise ValueError('Full compatibility RTL is currently available only for STM32G030F6.')
    for key in ('units', 'includeDirs', 'defines', 'definesFiles', 'libraries', 'fixes'):
        values = config.get(key, [])
        if not isinstance(values, list) or not all(isinstance(item, str) and item.strip() for item in values):
            raise ValueError(f'{key} must be a list of non-empty strings.')
    unknown = set(config.get('libraries', [])) - set(LIBRARY_IDS)
    if unknown:
        raise ValueError('Unknown libraries: ' + ', '.join(sorted(unknown)))
    debug = config.get('debug', {})
    if not isinstance(debug, dict):
        raise ValueError('Invalid debug settings.')
    if not re.fullmatch(r'[A-Za-z0-9]*', debug.get('serial', ''), re.ASCII):
        raise ValueError('ST-Link serial must contain only ASCII letters and digits.')
    speed = swd_speed(config)
    if type(speed) is not int or not 100 <= speed <= 10000:
        raise ValueError('SWD speed must be between 100 and 10000 kHz.')
    if type(debug.get('connectUnderReset', False)) is not bool:
        raise ValueError('connectUnderReset must be true or false.')
    if not IDENTIFIER.fullmatch(debug.get('entryPoint', 'PASCALMAIN')):
        raise ValueError('Invalid debug entry symbol.')
    if 'miniH743' in config:
        import mini_h743
        mini_h743.validate(path, config)
    if 'weactCore' in config:
        import weact_core
        weact_core.validate(path, config)


def scaffold(parent, name, target):
    parent = Path(parent).resolve(strict=True)
    if not IDENTIFIER.fullmatch(name):
        raise ValueError('Use an ASCII Pascal identifier for the project name.')
    target = get_target(target).name
    folder = parent/name
    folder.mkdir()  # An existing project or folder is never overwritten.
    source = folder/(name + '.mpas')
    manifest = folder/MANIFEST
    config = {'version': 1, 'name': name, 'target': target, 'source': source.name,
              'profile': 'debug', 'fpu': 'auto', 'units': [], 'libraries': [],
              'defines': [], 'includeDirs': [], 'debug': {'connectUnderReset': False}}
    try:
        source.write_bytes((f'program {name};\r\n\r\nvar\r\n  Counter: LongWord;\r\n'
                            '\r\nbegin\r\n  Counter := 0;\r\n  while True do\r\n'
                            '    Counter := Counter + 1;\r\nend.\r\n').encode('ascii'))
        save(manifest, config)
    except Exception:
        source.unlink(missing_ok=True)
        folder.rmdir()
        raise
    return manifest


def output_dir(path, config, profile):
    key = hashlib.sha256(os.fsencode(os.path.normcase(str(Path(path).resolve())))).hexdigest()[:16]
    output = ROOT/'build'/'notepadpp'/key/get_target(config['target']).name
    if 'miniH743' in config:
        output /= config['miniH743'].get('variant', Path(path).parent.name)
    return output/profile


def native_project(config):
    return all(key in config for key in ('compiler', 'rtl', 'board', 'output'))


def build_command(path, config, profile, output):
    folder = Path(path).resolve().parent
    source = (folder/config['source']).resolve()
    if not source.is_file():
        raise FileNotFoundError(f'Main source missing: {source}')
    if 'miniH743' in config:
        import mini_h743
        return mini_h743.command(path, config, profile, output)
    if 'weactCore' in config:
        import weact_core
        return weact_core.command(config, profile, output)
    # Version 1 projects created by the VS Code extension use its native backend.
    if native_project(config):
        return [sys.executable, '-u', str(Path(__file__)), str(path), str(output), profile]
    args = [sys.executable, '-u', str(ROOT/'apc.py'), 'build', str(source),
            '--target', get_target(config['target']).name, '--profile', profile,
            '--fpu', config.get('fpu', 'auto'), '--rtl-profile', config.get('rtlProfile', 'compact'),
            '--output', str(output)]
    for key, flag in {'units': '--unit', 'includeDirs': '--include-dir', 'definesFiles': '--defines-file',
                      'libraries': '--library', 'defines': '--define', 'fixes': '--fix'}.items():
        for value in config.get(key, []):
            if key in ('units', 'includeDirs', 'definesFiles'):
                value = str((folder/value).resolve())
            args.extend((flag, value))
    return args


def build(path, config, profile, output, log):
    command = build_command(path, config, profile, output)
    # pythonw is suitable for the GUI; compiler output needs the console Python executable.
    console_python = Path(command[0]).with_name('python.exe')
    if console_python.is_file():
        command[0] = str(console_python)
    marker = output/'build-result.json'
    with subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
                          env=dict(os.environ, PYTHONIOENCODING='utf-8'),
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as process:
        for line in process.stdout:
            log(line.rstrip('\r\n'))
        if process.wait():
            raise RuntimeError('Build failed. See compiler output above.')
    report = json.loads(marker.read_text(encoding='utf-8'))
    image = Path(report['elf']).resolve(strict=True)
    if report['status'] != 'passed' or report['profile'] != profile or image.parent != output:
        raise RuntimeError('Build result does not match the requested project/profile.')
    if report.get('target', config['target']) != get_target(config['target']).name:
        raise RuntimeError('Build result target does not match the requested target.')
    return image


def diagnostic(text, folder):
    match = DIAGNOSTIC.fullmatch(text)
    if match is None:
        return None
    filename, line, column, _ = match.groups()
    path = (folder/filename).resolve()
    return (path, int(line), int(column or 1)) if path.is_file() else None


class SourceMap:
    def __init__(self, output):
        self.output = output
        self.maps = {}
        self.reverse = {}
        self.inputs = {}
        self.indexed = set()
        for path in (output/'generated').glob('*.map.json'):
            mapping = json.loads(path.read_text(encoding='utf-8'))
            generated = path.with_suffix('').with_suffix('.pas').resolve()
            if not generated.is_file() or generated.read_bytes() != mapping['generated'].encode('utf-8'):
                continue
            self.maps[generated] = mapping
            for path in mapping['preprocessor']['origins']:
                self.inputs.setdefault(Path(path).resolve(), []).append(generated)

    def location(self, file, line):
        path = (self.output/file).resolve()
        mapping = self.maps.get(path)
        if mapping is None and not Path(file).is_absolute():
            matches = [key for key in self.maps if key.name.casefold() == path.name.casefold()]
            if len(matches) == 1:
                path = matches[0]
                mapping = self.maps[path]
        if mapping is None:
            return path, line, 1
        lines = mapping['generated'].splitlines()
        if not 1 <= line <= len(lines):
            raise ValueError(f'Invalid DWARF source line: {file}:{line}')
        text = lines[line-1]
        column = len(text) - len(text.lstrip()) + 1
        row, col = compiler_location(mapping, line, column)
        filename, row, col = source_location(mapping['preprocessor'], row, col)
        return Path(filename).resolve(), row, col

    def index(self, gdb, source=None):
        from debugger import mi_arg
        names = gdb.command('-file-list-exec-source-files').get('files', [])
        by_path = {(self.output/(f.get('fullname') or f['file'])).resolve(): f['file'] for f in names}
        files = self.maps if source is None else self.inputs.get(source, [])
        for generated in files:
            if generated in self.indexed or generated not in by_path:
                continue
            result = gdb.command('-symbol-list-lines ' + mi_arg(by_path[generated]))
            rows = {}
            for entry in result.get('lines', []):
                line = int(entry['line'])
                if line > 0:
                    if line not in rows:
                        rows[line] = self.location(generated, line)
                    file, row, _ = rows[line]
                    self.reverse.setdefault((file, row), set()).add(int(entry['pc'], 16))
            self.indexed.add(generated)


def main():
    from apc import backend
    parser = argparse.ArgumentParser(description='Build a native version 1 ArmPascal project.')
    parser.add_argument('project', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('profile', choices=('debug', 'release'))
    args = parser.parse_args()
    try:
        module = backend()
        config = module.load_project(args.project)
        output = args.output.resolve()
        managed = ROOT/'build'/'notepadpp'
        if output == managed or not output.is_relative_to(managed):
            raise ValueError('Native workspace builds must write below build/notepadpp.')
        if any(config[key].is_relative_to(output) for key in ('source', 'board', 'rtl')):
            raise ValueError('Build output must be separate from project inputs.')
        config['output'] = output
        with module.project_lock(output):
            module.build(config, args.profile)
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
