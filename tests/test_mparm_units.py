"""Strict replacement of an unsupported mPARM positional library by Pascal source."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from compat.mparm import parse_mparm, verify_unit_links

WORK = ROOT / 'build/mparm-units'
PROJECT = b'[DEVICE]\r\nName=STM32F401CC\r\nClock=84000000\r\n[FILES]\r\nFile0=Probe.mpas\r\n'
UNIT = (b'unit OwnMath;\r\ninterface\r\nfunction Triple(X: DWord): DWord;\r\n'
        b'implementation\r\nfunction Triple(X: DWord): DWord;\r\n'
        b'begin Result := X * 3; end;\r\nend.\r\n')
PROGRAM = (b'program Probe;\r\nuses OwnMath;\r\nvar Results: array[0..2] of DWord;\r\nbegin\r\n'
           b'  Results[0] := Triple(14);\r\n  Results[1] := Triple(19);\r\n'
           b'  Results[2] := $600D0091;\r\n  while True do;\r\nend.\r\n')


class MparmUnitsTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name) / 'Probe.mppar'
        self.project.write_bytes(PROJECT)
        self.unit = self.project.with_name('OwnMath.mpas')
        self.unit.write_bytes(UNIT)
        self.rule = f'Vendor.emcl={self.unit}'
        self.args = ['-N', str(self.project), 'VENDOR.EMCL', 'Probe.mpas']

    def test_record_explicit_mapping(self):
        *_, info = parse_mparm(self.args, fpc_settings=True, emcl_units=[self.rule])
        self.assertEqual(info['vendorLibrariesReplaced'], [])
        self.assertEqual(info['vendorUnits'], [dict(source=str(self.unit), unit='OwnMath',
                                                    library='VENDOR.EMCL', sha256=sha256(UNIT).hexdigest())])

    def test_opt_in_and_matching_argument_required(self):
        with self.assertRaisesRegex(ValueError, 'requires --fpc-settings'):
            parse_mparm(self.args, emcl_units=[self.rule])
        with self.assertRaisesRegex(ValueError, 'No project migration rule'):
            parse_mparm(self.args, fpc_settings=True)
        with self.assertRaisesRegex(ValueError, 'Unused --emcl-unit'):
            parse_mparm(self.args[:2], fpc_settings=True, emcl_units=[self.rule])

    def test_missing_ambiguous_or_excluded_unit(self):
        for rules in ([self.rule, self.rule], [self.rule, f'Other.emcl={self.unit}'],
                      [f'__Lib_Math.emcl={self.unit}'], [self.rule + 's'], ['Vendor.emcl=missing.mpas']):
            with self.subTest(rules=rules), self.assertRaisesRegex(ValueError, '^MPARM001:'):
                parse_mparm(self.args, fpc_settings=True, emcl_units=rules)
        with self.assertRaisesRegex(ValueError, 'cannot also be excluded'):
            parse_mparm(self.args, fpc_settings=True, emcl_units=[self.rule], exclude_units=[str(self.unit)])

    def test_no_basename_guess_or_repeated_library(self):
        for args in ([*self.args, 'vendor.emcl'], [*self.args[:2], 'dir/Vendor.emcl']):
            with self.assertRaisesRegex(ValueError, 'exactly one bare library'):
                parse_mparm(args, fpc_settings=True, emcl_units=[self.rule])

    def test_changed_replacement_rejected_even_with_a_call(self):
        *_, info = parse_mparm(self.args, fpc_settings=True, emcl_units=[self.rule])
        changed = UNIT + b'\r\n'
        self.unit.write_bytes(changed)
        translated = [(None, None, {'unit': 'Probe'}),
                      (self.unit, changed.decode('ascii'), {'kind': 'unit', 'unit': 'OwnMath'})]
        asm = '08000000 <main>:\n 8000000: f000 f801 bl 8000006 <OWNMATH_$_TRIPLE>'
        with self.assertRaisesRegex(ValueError, 'source mismatch'):
            verify_unit_links(info['vendorUnits'], [self.project, self.unit], translated, asm)

    def test_link_evidence_is_specific_to_program_and_unit(self):
        *_, info = parse_mparm(self.args, fpc_settings=True, emcl_units=[self.rule])
        translated = [(None, None, {'unit': 'Probe'}),
                      (self.unit, UNIT.decode('ascii'), {'kind': 'unit', 'unit': 'OwnMath'})]
        for caller, callee in [('OTHER', 'OWNMATH'), ('main', 'OWNMATH2')]:
            asm = f'08000000 <{caller}>:\n 8000000: f000 f801 bl 8000006 <{callee}_$$_TRIPLE>'
            with self.assertRaisesRegex(ValueError, 'No direct program call'):
                verify_unit_links(info['vendorUnits'], [self.project, self.unit], translated, asm)


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    for profile in ('debug', 'release'):
        images = []
        for mode in ('additional', 'listed', 'unused'):
            inputs = WORK / 'source with spaces' / mode
            inputs.mkdir(parents=True, exist_ok=True)
            project = inputs / 'Probe.mppar'
            source = inputs / 'Probe.mpas'
            unit = inputs / 'OwnMath.mpas'
            unit.write_bytes(UNIT)
            listed = mode == 'listed'
            project.write_bytes(PROJECT + (b'File1=OwnMath.mpas\r\n' if listed else b''))
            source.write_bytes(PROGRAM if mode != 'unused' else PROGRAM.replace(b'Triple', b''))
            out = WORK / profile / mode
            args = [sys.executable, '-B', str(ROOT/'apc.py'), 'mparm', '--profile', profile,
                    '--output', str(out), '--fpc-settings', '--emcl-unit', f'Vendor.emcl={unit}',
                    '--', '-MSF', '-N', str(project), 'Vendor.emcl', 'Probe.mpas']
            if listed:
                args.append('OwnMath.mpas')
            run = subprocess.run(args, cwd=ROOT, capture_output=True, timeout=90)
            marker = out / 'build-result.json'
            assert b'MPARM005' in run.stderr, run.stderr
            if mode == 'unused':
                assert run.returncode == 1 and b'No direct program call' in run.stderr, run.stderr
                assert not marker.exists() and b'BUILD OK' not in run.stdout
                for suffix in ('bin', 'hex', 'elf'):
                    assert not (out / f'Probe.{suffix}').exists()
                    assert any(out.glob(f'Probe.{suffix}.*.invalid'))
                print(profile, mode, 'correctly rejected')
                continue
            assert run.returncode == 0, (run.stderr, run.stdout)
            data = json.loads(marker.read_bytes())
            assert data['legacyProject']['additionalSources'] == ([] if listed else [str(unit)])
            mapping, = data['mparmInvocation']['vendorUnits']
            assert mapping['sha256'] == sha256(UNIT).hexdigest()
            assert any(symbol.startswith('OWNMATH_$$_TRIPLE') for symbol in mapping['linkedCalls'])
            values, stats = arm_emulator.execute_target(out, 'Probe', 2, 0x600D0091, get_target('STM32F401CC'))
            assert values == [42, 57], values
            images.append((out / 'Probe.bin').read_bytes())
            assert sha256(images[-1]).hexdigest() == data['sha256']
            print(profile, mode, values, stats['cpuModel'], data['sha256'])
        assert images[0] == images[1]

    # Reuse the last (unused) module and inspect the instant the linker returns.
    from unittest.mock import patch
    import apc
    import compat.armbuild as armbuild
    link = armbuild.build
    observed = []

    def observe(*params, **kwargs):
        result = link(*params, **kwargs)
        observed.append(marker.exists())
        return result

    with patch.object(armbuild, 'build', observe):
        assert apc.main(args[3:]) == 1
    assert observed == [False], observed
    print('No provisional success between linking and verification')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
