"""Driver-only probes for the mPARM option boundary, using a synthetic manifest."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import apc

WORK = ROOT / 'build/mparm-options'
PROJECT = WORK / 'Project with spaces.mppar'
SOURCES = ['Project.mpas'] + [f'Unit{i}.mpas' for i in range(1, 7)]
MANIFEST = ('[DEVICE]\r\nName=STM32F401CC\r\nClock=84000000\r\n[FILES]\r\n' +
            ''.join(f'File{i}={name}\r\n' for i, name in enumerate(SOURCES))).encode('ascii')
PATHS = [WORK / sub for sub in ('Defs', 'Uses/ST M4', 'Project', 'Timer')]
FLAGS = ['-MSF', '-DBG', '-pSTM32F401CC', '-UICD', '-LHF', '-BIN', '-Y', '-DL', '-SSA',
         '-RA', '-O11111114', '-fo84', *[f'-SP"{p}"' for p in PATHS]]
LIBRARIES = [f'__Lib_{name}.emcl' for name in (
    'Math', 'MathDouble', 'Delays', 'System_4XX', 'GPIO_32F401x_Defs', 'GPIO_32F4x1',
    'String', 'Conversions', 'Trigon', 'Button', 'I2C_32F4x1_123', 'UART_126')]


class MparmOptionsTests(unittest.TestCase):
    def invoke(self, legacy, *options):
        stderr = StringIO()
        with (patch.object(apc, 'build', return_value={}) as build,
              patch.object(Path, 'read_bytes', return_value=MANIFEST),
              redirect_stderr(stderr), redirect_stdout(StringIO())):
            status = apc.main(['mparm', *options, '--', '-N' + str(PROJECT), *legacy])
        return status, stderr.getvalue(), build

    def reject(self, legacy, expected, *options):
        status, stderr, build = self.invoke(legacy, *options)
        self.assertEqual(status, 1)
        self.assertIn('MPARM001:', stderr)
        self.assertIn(expected, stderr)
        build.assert_not_called()

    def test_strict_requires_explicit_consent(self):
        for flag in ('-UICD', '-uicd'):
            self.reject(['-DBG', flag], '-UICD requires --fpc-settings')
        self.reject(['-Y'], 'require --fpc-settings')
        self.reject([LIBRARIES[0]], 'require --fpc-settings')

    def test_no_implicit_debug_and_no_claim_of_replacement(self):
        for legacy, options, expected in (
            (['-uicd'], [], 'release'),
            (['-UICD', '-DBG'], [], 'debug'),
            (['-DBG', '-UICD'], ['--profile', 'release'], 'release'),
        ):
            status, stderr, build = self.invoke(legacy, '--fpc-settings', *options)
            self.assertEqual(status, 0)
            self.assertIn('MPARM003: -UICD omitted', stderr)
            self.assertIn('no FPC equivalent', stderr)
            self.assertIn('HW_DEBUG', stderr)
            self.assertNotIn('MPARM002', stderr)
            self.assertEqual(build.call_args.args[3], expected)
            self.assertNotIn('defines', build.call_args.kwargs)
            info = build.call_args.kwargs['mparm']
            self.assertEqual(info['vendorOptionsOmitted'], ['-UICD'])
            self.assertNotIn('-UICD', info['translatedFlags'] + info['vendorOptionsReplaced'])

    def test_repeated_option_warns_once(self):
        status, stderr, build = self.invoke(['-UICD', '-uicd'], '--fpc-settings')
        self.assertEqual(status, 0)
        self.assertEqual(stderr.count('MPARM003:'), 1)
        self.assertEqual(build.call_args.kwargs['mparm']['vendorOptionsOmitted'], ['-UICD'])

    def test_neutral_command_with_four_search_paths_and_known_libraries(self):
        status, stderr, build = self.invoke([*FLAGS, *LIBRARIES, *SOURCES], '--fpc-settings',
                                            '--library', 'gpio-f401')
        self.assertEqual(status, 0)
        self.assertIn('MPARM003: -UICD omitted', stderr)
        self.assertIn('MPARM002: FPC replaces: -Y, -DL, -SSA, -O11111114, __Lib_Math.emcl', stderr)
        self.assertEqual(build.call_args.args[3], 'debug')
        self.assertEqual(build.call_args.kwargs['include_dirs'], PATHS)
        self.assertEqual(build.call_args.kwargs['libraries'], ['gpio-f401'])
        info = build.call_args.kwargs['mparm']
        self.assertEqual(info['deviceOption'], 'STM32F401CC')
        self.assertEqual(info['clockOptionHz'], 84_000_000)
        self.assertEqual(info['translatedFlags'], ['-MSF', '-DBG', '-LHF', '-BIN', '-RA'])
        self.assertEqual(info['vendorLibrariesReplaced'], LIBRARIES)
        self.assertEqual(info['positionalSources'], SOURCES)

    def test_unknown_options_and_unmapped_usb_remain_errors(self):
        for options in ([], ['--fpc-settings']):
            for flag in ('-UICDX', '-UICD=1', '-HEAP2000', '-O11111115'):
                self.reject([flag], 'Unsupported option ' + flag, *options)
        usb = '__Lib_USB_32F4xx.emcl'
        self.reject([*FLAGS, *LIBRARIES, usb, *SOURCES], 'No project migration rule for vendor library ' + usb,
                    '--fpc-settings')

    def test_manifest_validation_still_applies(self):
        for args, message in ((['-FO16'], 'differs from the project clock'),
                              (['-PSTM32F401RC'], 'differs from the project device'),
                              (SOURCES[::-1], 'must match the order')):
            self.reject(['-UICD', *args], message, '--fpc-settings')

    def test_no_warning_without_uicd(self):
        status, stderr, build = self.invoke(['-DBG'])
        self.assertEqual((status, stderr), (0, ''))
        self.assertNotIn('vendorOptionsOmitted', build.call_args.kwargs['mparm'])


def check_linked():
    """Optional real driver check with a local toolchain. Never access a board."""
    import hashlib
    import json
    import subprocess

    if not __debug__:
        raise RuntimeError('Assertions required')
    for directory in PATHS:
        directory.mkdir(parents=True, exist_ok=True)
    PROJECT.write_bytes(MANIFEST)
    (WORK / SOURCES[0]).write_bytes(
        b'program Project;\r\nuses Unit1, Unit2, Unit3, Unit4, Unit5, Unit6;\r\nbegin\r\n'
        b'{$IFDEF HW_DEBUG}\r\n  UnexpectedHardwareDebugger;\r\n{$ENDIF}\r\n'
        b'  while True do;\r\nend.\r\n')
    for name in SOURCES[1:]:
        unit = Path(name).stem
        folder = PATHS[1] if unit == 'Unit6' else WORK
        (folder / name).write_bytes(f'unit {unit};\r\ninterface\r\nimplementation\r\nend.\r\n'.encode('ascii'))

    def invoke(label, legacy, opts):
        out = WORK / label
        args = [sys.executable, '-B', str(ROOT/'apc.py'), 'mparm', '--output', str(out),
                *opts, '--', '-N' + str(PROJECT), *legacy]
        run = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, errors='replace', timeout=90)
        return out, run

    opts = ['--fpc-settings', '--library', 'gpio-f401']
    for label, args, settings, diagnostic in (
        ('strict', FLAGS, [], '-UICD requires --fpc-settings'),
        ('unknown', ['-UICDX'], opts, 'Unsupported option -UICDX'),
        ('usb', [*FLAGS, *LIBRARIES, '__Lib_USB_32F4xx.emcl', *SOURCES], opts,
         'No project migration rule for vendor library __Lib_USB_32F4xx.emcl')
    ):
        out, run = invoke(label, args, settings)
        assert run.returncode == 1 and diagnostic in run.stderr, run.stderr
        assert not (out / 'build-result.json').exists()
    for profile in ('debug', 'release'):
        hashes = []
        for uicd in (False, True):
            flags = [opt for opt in FLAGS if (uicd or opt != '-UICD') and (profile == 'debug' or opt != '-DBG')]
            out, run = invoke(f'{profile}-{int(uicd)}', [*flags, *LIBRARIES, *SOURCES], opts)
            assert run.returncode == 0, (run.stderr, run.stdout)
            assert ('MPARM003: -UICD omitted' in run.stderr) == uicd
            assert 'MPARM002' in run.stderr and 'mparmInvocation' not in run.stdout
            data = json.loads((out / 'build-result.json').read_bytes())
            assert data['target'] == 'STM32F401CC' and data['profile'] == profile
            assert data['mparmInvocation'].get('vendorOptionsOmitted', []) == (['-UICD'] if uicd else [])
            assert data['mparmInvocation']['vendorLibrariesReplaced'] == LIBRARIES
            assert data['legacyProject']['searchPaths'] == [str(path) for path in PATHS]
            assert [lib['unit'] for lib in data['runtimeLibraries']] == ['MikroGPIOF401']
            assert 'hw_debug' not in data['preprocessing']['flags']
            assert data['legacyProject']['sources'][-1] == str(PATHS[1] / 'Unit6.mpas')
            image = (out / 'Project.bin').read_bytes()
            assert (out / 'Project.hex').is_file() and (out / 'Project.elf').is_file()
            assert hashlib.sha256(image).hexdigest() == data['sha256']
            hashes.append(data['sha256'])
            print(out.name, len(image), data['sha256'])
        assert hashes[0] == hashes[1], hashes


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
