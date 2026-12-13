"""Replay the normalized mPARM invocation with a separate output directory."""
from contextlib import redirect_stdout, redirect_stderr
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

WORK = ROOT / 'build/mparm-invocation'
NAMES = ['TraceProbe.mpas', *(f'Part{i}.mpas' for i in range(1, 6)), 'Omitted.mpas']
LIBS = [f'__Lib_{name}.emcl' for name in (
    'Math', 'MathDouble', 'Delays', 'System_4XX', 'GPIO_32F401x_Defs', 'GPIO_32F4x1',
    'String', 'Conversions', 'Trigon', 'Button', 'I2C_32F4x1_123', 'UART_126')]


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    return path


def probe(base):
    project = write(base / 'Trace Probe.mppar',
                    '[DEVICE]\nName=STM32F401CC\nClock=84000000\n[FILES]\n' +
                    ''.join(f'File{i}={name}\n' for i, name in enumerate(NAMES)))
    write(base / NAMES[0], """program TraceProbe;
uses Part1, Part2, Part3, Part4, Part5, OwnCompute;
var Results: array[0..2] of DWord;
begin
  {$IFDEF ProbeFlag}
  Results[0] := Scale(11);
  {$ELSE}
  Results[0] := 0;
  {$ENDIF}
  Results[1] := Scale(17);
  Results[2] := $600D0095;
  while True do;
end.
""")
    dirs = [base / name for name in ('Defs', 'Units with spaces', 'Local', 'Common')]
    for directory in dirs:
        directory.mkdir(exist_ok=True)
    for name in NAMES[1:-1]:
        write(dirs[1] / name, f'unit {Path(name).stem};\ninterface\nimplementation\nend.\n')
    write(dirs[0] / 'Flags.pld', '// PRIVATE_COMMENT_SENTINEL\nProbeFlag\n')
    write(dirs[2] / 'Flags.pld', 'OtherFlag\n')
    replacement = write(base / 'OwnCompute.mpas',
                        'unit OwnCompute;\ninterface\nfunction Scale(x:DWord):DWord;\nimplementation\n'
                        'function Scale(x:DWord):DWord;\nbegin Result:=x*3; end;\nend.\n')
    driver = ['--fpc-settings', '--fpu', 'hardware', '--library', 'gpio-f401',
              '--emcl-unit', f'Extra.emcl={replacement}', '--exclude-unit', NAMES[-1]]
    legacy = ['-MSF', '-DBG', '-pSTM32F401CC', '-UICD', '-LHF', '-BIN', '-Y', '-DL', '-SSA',
              '-RA', '-O11111114', '-fo84', '-N', str(project),
              f'-SP"{dirs[0]}"', '-sp', str(dirs[1]), '-SP'+str(dirs[2]), '-SP'+str(dirs[3]),
              *LIBS, 'Extra.emcl', 'Flags.pld', *NAMES]
    return driver, legacy


def run_cli(output, args, cwd=ROOT):
    command = [sys.executable, '-B', str(ROOT/'apc.py'), 'mparm', '--output', str(output), *args]
    return subprocess.run(command, cwd=cwd, capture_output=True, timeout=90)


def replay_args(info):
    args = [*info['driverArguments'], '--', *info['legacyArguments']]
    encoded = json.dumps(args, separators=(',', ':')).encode('ascii')
    if sha256(encoded).hexdigest() != info['argumentsSha256']:
        raise ValueError('Invocation digest mismatch')
    return args


class InvocationTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.driver, self.legacy = probe(self.base)
        self.out = self.base / 'Output not part of command identity'

    def invoke(self, driver, legacy, failure=None):
        stderr = StringIO()
        with (patch.object(apc, 'build', return_value={}) as build,
              redirect_stdout(StringIO()), redirect_stderr(stderr)):
            status = apc.main(['mparm', '--output', str(self.out), *driver, '--', *legacy])
        if failure is not None:
            self.assertEqual(status, 1)
            self.assertIn(failure, stderr.getvalue())
            build.assert_not_called()
            self.assertFalse((self.out / 'build-result.json').exists())
            return
        self.assertEqual(status, 0, stderr.getvalue())
        info = build.call_args.kwargs['mparm']
        self.assertEqual(info['effectiveProfile'], build.call_args.args[3])
        replay_args(info)
        return info

    def test_selected_profile_and_origin(self):
        base = ['-N', str(self.base / 'Trace Probe.mppar')]
        for driver, legacy, profile, origin in [
            ([], base, 'release', 'default'),
            ([], [*base, '-DBG'], 'debug', '-DBG'),
            (['--profile', 'release'], [*base, '-DBG'], 'release', '--profile'),
            (['--profile', 'debug'], base, 'debug', '--profile'),
        ]:
            with self.subTest(driver=driver, legacy=legacy):
                info = self.invoke(driver, legacy)
                self.assertEqual((info['effectiveProfile'], info['profileSource']), (profile, origin))
                self.assertNotIn('--fpc-settings', info['driverArguments'])

    def test_interleaving_and_duplicate_arguments(self):
        original = self.invoke(self.driver, self.legacy)
        modified = self.legacy.copy()
        modified.remove('Flags.pld')
        modified.insert(1, 'Flags.pld')
        moved = self.invoke(self.driver, modified)
        self.assertNotEqual(original['argumentsSha256'], moved['argumentsSha256'])
        self.assertEqual(moved['legacyArguments'][1], str(self.base / 'Defs/Flags.pld'))
        modified.extend(['-uicd', self.legacy[14]])
        duplicate = self.invoke(self.driver, modified)
        self.assertNotEqual(moved['argumentsSha256'], duplicate['argumentsSha256'])
        self.assertEqual(duplicate['vendorOptionsOmitted'], ['-UICD'])
        self.assertEqual(duplicate['legacyArguments'].count('-UICD'), 2)
        self.assertEqual(duplicate['legacyArguments'].count('-SP'), 5)
        self.assertEqual(duplicate['legacyArguments'][-2:], ['-SP', str(self.base / 'Defs')])

    def test_normalized_spelling_and_ordered_sources(self):
        original = self.invoke(self.driver, self.legacy)
        normalized = replay_args(original)
        split = normalized.index('--')
        again = self.invoke(normalized[:split], normalized[split+1:])
        self.assertEqual(original, again)
        self.assertEqual(original['legacyArguments'][-len(NAMES):], NAMES)
        self.assertIn('--library=gpio-f401', original['driverArguments'])
        self.assertIn('--exclude-unit=Omitted.mpas', original['driverArguments'])
        self.assertIn('--fpc-settings', original['driverArguments'])

    def test_record_driver_settings_without_changing_acceptance_rules(self):
        # Before target-specific checks, verify the parser records all enabled switches.
        opts = ['--profile', 'release', '--dtcm-layout', 'goz-shuttle',
                '--legacy-fpscr', '--optimize-size']
        info = self.invoke([*self.driver, *opts], self.legacy)
        self.assertTrue(set(opts).issubset(info['driverArguments']))
        self.assertNotIn('--goz-g2t-legacy-fpscr', info['driverArguments'])

    def test_no_environment_output_directory_or_pld_text(self):
        with patch.dict('os.environ', {'PROBE_PRIVATE': 'PRIVATE_ENV_SENTINEL'}):
            info = self.invoke(self.driver, self.legacy)
        text = json.dumps(info)
        for excluded in (self.out.name, 'PRIVATE_ENV_SENTINEL', 'PRIVATE_COMMENT_SENTINEL', '--output'):
            self.assertNotIn(excluded, text)

    def test_reject_unknown_strict_and_invalid_inputs(self):
        self.invoke([], self.legacy, 'requires --fpc-settings')
        self.invoke(self.driver, [*self.legacy, '-Unexpected'], 'Unsupported option')
        self.invoke(self.driver, [*self.legacy, 'missing.pld'], 'PLD file not found')
        self.invoke(self.driver, [*self.legacy, 'extra.mpas'], 'match the order')

    def test_vendor_directory_is_not_an_input_but_pascal_token_is_preserved(self):
        legacy = self.legacy.copy()
        prefixed = 'vendor folder\\' + LIBS[0]
        legacy[legacy.index(LIBS[0])] = prefixed
        legacy[legacy.index(NAMES[0])] = './' + NAMES[0]
        info = self.invoke(self.driver, legacy)
        self.assertIn(prefixed, info['vendorLibrariesReplaced'])
        self.assertNotIn(prefixed, info['legacyArguments'])
        self.assertIn(LIBS[0], info['legacyArguments'])
        self.assertIn('./' + NAMES[0], info['legacyArguments'])
        replay = replay_args(info)
        split = replay.index('--')
        again = self.invoke(replay[:split], replay[split+1:])
        self.assertNotEqual(info['vendorLibrariesReplaced'], again['vendorLibrariesReplaced'])
        self.assertEqual(info['argumentsSha256'], again['argumentsSha256'])

    def test_mapping_order_and_operand_order_are_independent(self):
        source = write(self.base / 'Second.mpas', 'unit Second;\ninterface\nimplementation\nend.\n')
        driver = [*self.driver, '--emcl-unit', f'Second.emcl={source}']
        legacy = self.legacy.copy()
        legacy.insert(legacy.index('Extra.emcl'), 'SECOND.EMCL')
        info = self.invoke(driver, legacy)
        rules = [arg for arg in info['driverArguments'] if arg.startswith('--emcl-unit=')]
        self.assertEqual(rules, [f"--emcl-unit=Extra.emcl={self.base / 'OwnCompute.mpas'}",
                                 f'--emcl-unit=SECOND.EMCL={source}'])
        order = info['legacyArguments']
        self.assertLess(order.index('SECOND.EMCL'), order.index('Extra.emcl'))

    def test_digest_accounts_for_driver_profile(self):
        implicit = self.invoke(self.driver, self.legacy)
        explicit = self.invoke([*self.driver, '--profile', 'debug'], self.legacy)
        self.assertEqual(implicit['effectiveProfile'], explicit['effectiveProfile'])
        self.assertNotEqual(implicit['argumentsSha256'], explicit['argumentsSha256'])
        explicit['driverArguments'].append('--optimize-size')
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            replay_args(explicit)


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    driver, legacy = probe(WORK / 'inputs')
    for profile in ('debug', 'release'):
        options = driver if profile == 'debug' else [*driver, '--profile', 'release']
        args = [*options, '--', *legacy]
        evidence = []
        for mode in ('original', 'replay'):
            out = WORK / 'linked' / profile / mode
            run = run_cli(out, args, ROOT if mode == 'original' else WORK)
            assert run.returncode == 0, (run.stderr, run.stdout)
            assert all(code in run.stderr for code in (b'MPARM002:', b'MPARM003:', b'MPARM005:'))
            assert b'mparmInvocation' not in run.stdout
            data = json.loads((out / 'build-result.json').read_bytes())
            info = data['mparmInvocation']
            assert info['effectiveProfile'] == data['profile'] == profile
            assert info['profileSource'] == ('-DBG' if profile == 'debug' else '--profile')
            assert info['legacyArguments'].count('-SP') == 4
            assert info['vendorLibrariesReplaced'] == LIBS
            assert info['positionalSources'] == NAMES
            assert info['vendorUnits'][0]['linkedCalls']
            assert 'PRIVATE_COMMENT_SENTINEL' not in json.dumps(data)
            args = replay_args(info)
            binary = (out / 'TraceProbe.bin').read_bytes()
            assert sha256(binary).hexdigest() == data['sha256']
            asm = (out / 'TraceProbe.disasm.txt').read_text(encoding='ascii')
            assert len(re.findall(r'\bbl\s+\w+\s+<OWNCOMPUTE_\$\$_SCALE', asm)) == 2
            values, stats = arm_emulator.execute_target(out, 'TraceProbe', 2, 0x600D0095,
                                                        get_target('STM32F401CC'))
            assert values == [33, 51], values
            print(profile, mode, stats['cpuModel'], values, data['sha256'], info['argumentsSha256'])
            evidence.append((info, binary, asm, data['preprocessing'], data['legacyProject']))
        assert evidence[0] == evidence[1]


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
