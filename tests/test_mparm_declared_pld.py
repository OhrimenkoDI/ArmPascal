"""Resolve positional definitions in the project search path with explicit vendor units."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import apc
from compat.mparm import parse_mparm

WORK = ROOT/'build/mparm-stage-1052'
NAMES = ['FlagProbe.mpas', 'Adjust.mpas', *(f'Part{i}.mpas' for i in range(1, 6))]
LIBS = [f'__Lib_{name}.emcl' for name in (
    'Math', 'MathDouble', 'Delays', 'System_4XX', 'GPIO_32F401x_Defs', 'GPIO_32F4x1',
    'String', 'Conversions', 'Trigon', 'Button', 'I2C_32F4x1_123', 'UART_126')]
UNKNOWN = '__Lib_USB_32F4xx.emcl'
MAIN = """program FlagProbe;
var Results: array[0..3] of DWord;
begin
  Results[0] := Triple(14);
  Results[1] := PlusTwo(15);
  {$IFDEF ProjectValue}
  Results[2] := 101;
  {$ELSE}
  Results[2] := 202;
  {$ENDIF}
  Results[3] := $600D0105;
  while True do;
end.
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    return path


def unit(path, name, expr):
    return write(path, f'unit {path.stem};\ninterface\nfunction {name}(x:DWord):DWord;\n'
                 f'implementation\nfunction {name}(x:DWord):DWord;\nbegin Result:=x{expr}; end;\nend.\n')


def fixture(base):
    dirs = [base/name for name in ('Defs', 'ST M4', 'Local', 'Common')]
    for directory in dirs:
        directory.mkdir(parents=True, exist_ok=True)
    project = write(base/'FlagProbe.mppar', '[DEVICE]\nName=STM32F401CC\nClock=84000000\n[FILES]\n' +
                    ''.join(f'File{i}={name}\n' for i, name in enumerate(NAMES)) +
                    '[PLDS]\nFile0=Build.pld\n[SEARCH_PATH]\nPath0=Absent\n'
                    'Path1=Project defs\nPath2=Alternative\n')
    write(base/NAMES[0], MAIN)
    for name in NAMES[2:]:
        write(dirs[1]/name, f'unit {Path(name).stem};\ninterface\nimplementation\nend.\n')
    unit(dirs[3]/'Adjust.mpas', 'PlusTwo', '+2')
    own = unit(dirs[2]/'OwnMath.mpas', 'Triple', '*3')
    write(base/'Project defs/Build.pld', 'ProjectValue\n')
    write(base/'Alternative/Build.pld', 'DifferentValue\n')
    driver = ['--fpc-settings', '--emcl-unit', f'{UNKNOWN}={own}']
    legacy = ['-MSF', '-DBG', '-pSTM32F401CC', '-UICD', '-LHF', '-BIN', '-Y', '-DL', '-SSA',
              '-RA', '-O11111114', '-fo84', '-N'+str(project), *['-SP'+str(p) for p in dirs],
              *LIBS, UNKNOWN, 'Build.pld', *NAMES]
    return driver, legacy


def run(out, args, cwd=ROOT):
    command = [sys.executable, '-B', str(ROOT/'apc.py'), 'mparm', '--output', str(out), *args]
    return subprocess.run(command, cwd=cwd, text=True, errors='replace', capture_output=True, timeout=90)


class DeclaredPldTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.driver, self.legacy = fixture(self.root)
        self.declared = self.root/'Project defs/Build.pld'

    def parse(self, args):
        _, _, files, info = parse_mparm(args, fpc_settings=True, emcl_units=[self.driver[-1]])
        return files, info

    def test_project_declared_and_replayed_absolute_path(self):
        files, info = self.parse(self.legacy)
        self.assertEqual(files, [self.declared])
        self.assertEqual(info['definesPathChecks'], [{'index': 0, 'path': str(self.declared)}])
        self.assertEqual(self.parse(info['legacyArguments']), (files, info))

    def test_cli_and_project_root_keep_priority(self):
        for folder in ('Common', 'Defs', ''):
            path = write(self.root/folder/'Build.pld', 'TestFlag\n')
            self.assertEqual(self.parse(self.legacy)[0], [path])

    def test_repeat_and_independent_cli_file(self):
        other = write(self.root/'ST M4/Extra.pld', 'ExtraFlag\n')
        files, info = self.parse([*self.legacy, './Build.pld', 'Extra.pld'])
        self.assertEqual(files, [self.declared, self.declared, other])
        self.assertEqual(len(info['definesPathChecks']), 1)
        self.assertEqual(info['legacyArguments'].count(str(self.declared)), 2)

    def test_extra_pld_does_not_gain_project_lookup(self):
        write(self.root/'Project defs/Unlisted.pld', 'Unlisted\n')
        with self.assertRaisesRegex(ValueError, 'MPARM001: PLD file not found: Unlisted.pld'):
            self.parse([*self.legacy, 'Unlisted.pld'])

    def test_bare_library_rule_cannot_match_an_arbitrary_path(self):
        args = [str(self.root/a) if a == UNKNOWN else a for a in self.legacy]
        with self.assertRaisesRegex(ValueError, 'MPARM001: Expected exactly one bare library'):
            self.parse(args)
        with self.assertRaisesRegex(ValueError, 'MPARM001: No project migration rule'):
            parse_mparm(self.legacy, fpc_settings=True)

    def test_shadowing_between_parse_and_lock_cannot_union_both_files(self):
        original = apc.build
        current = self.root/'Build.pld'
        out = self.root/'out'

        def shadow(*args, **kwargs):
            write(current, 'CompetingValue\n')
            return original(*args, **kwargs)

        stdout, stderr = StringIO(), StringIO()
        with (patch.object(apc, 'build', shadow), redirect_stdout(stdout), redirect_stderr(stderr),
              patch.object(apc, 'translate', side_effect=AssertionError('reached translation'))):
            status = apc.main(['mparm', '--output', str(out), *self.driver, '--', *self.legacy])
        self.assertEqual(status, 1)
        self.assertIn(f'MPARM006: Positional project PLD selection changed: {self.declared} -> {current}',
                      stderr.getvalue())
        self.assertNotIn('BUILD OK', stdout.getvalue())
        self.assertFalse((out/'build-result.json').exists())


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    for profile in ('debug', 'release'):
        root = WORK/profile
        source = root/'source'
        driver, legacy = fixture(source)
        if profile == 'release':
            driver.extend(['--profile', 'release'])
        args = [*driver, '--', *legacy]
        reference = None
        for mode in ('project', 'positional', 'replay', 'cli'):
            out = root/mode
            selected = source/'Project defs/Build.pld'
            if mode == 'cli':
                driver, legacy = fixture(root/'override')
                if profile == 'release':
                    driver.extend(['--profile', 'release'])
                selected = write(root/'override/Defs/Build.pld', 'DifferentValue\n')
                args = [*driver, '--', *legacy]
            command = [a for a in args if a != 'Build.pld'] if mode == 'project' else args
            result = run(out, command, WORK if mode == 'replay' else ROOT)
            assert result.returncode == 0, (result.stderr, result.stdout)
            assert all(code in result.stderr for code in ('MPARM002:', 'MPARM003:', 'MPARM005:'))
            data = json.loads((out/'build-result.json').read_bytes())
            assert data['profile'] == profile and data['compilerSha256'] == data['rtlCompilerSha256']
            info = data['mparmInvocation']
            assert info['vendorLibrariesReplaced'] == LIBS and info['positionalSources'] == NAMES
            assert info['legacyArguments'].count('-SP') == 4
            row, = info['vendorUnits']
            assert row['library'] == UNKNOWN and row['unit'] == 'OwnMath'
            assert row['linkedCalls'][0].startswith('OWNMATH_$$_TRIPLE')
            assert info['resolvedInputs']['definesFiles'] == data['preprocessing']['definesFiles'] == [
                dict(path=str(selected), sha256=sha256(selected.read_bytes()).hexdigest())]
            if mode == 'positional':
                saved = info
                args = [*info['driverArguments'], '--', *info['legacyArguments']]
            elif mode == 'replay':
                assert saved == info
            if mode != 'project':
                assert info['definesPathChecks'] == [{'index': 0, 'path': str(selected)}]
            asm = (out/'FlagProbe.disasm.txt').read_text(encoding='ascii')
            for symbol in ('OWNMATH_$$_TRIPLE', 'ADJUST_$$_PLUSTWO'):
                assert len(re.findall(r'\bbl\s+\w+\s+<' + re.escape(symbol), asm)) == 1
            binary = (out/'FlagProbe.bin').read_bytes()
            assert sha256(binary).hexdigest() == data['sha256']
            if mode == 'project':
                reference = (asm, binary)
            elif mode != 'cli':
                assert reference == (asm, binary)
            values, stats = arm_emulator.execute_target(out, 'FlagProbe', 3, 0x600D0105, get_target('STM32F401CC'))
            assert values == [42, 17, 202 if mode == 'cli' else 101], values
            print(profile, mode, stats['cpuModel'], values, data['sha256'])


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
