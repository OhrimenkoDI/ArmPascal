"""A rejected replacement under --output cannot leave a previous success published."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import apc

WORK = ROOT/'build/mparm-stage-1010'


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))


def probe(root, other=False):
    write(root/'Probe.mppar', '[DEVICE]\nName=STM32F401CC\nClock=84000000\n[FILES]\nFile0=Probe.mpas\nFile1=OtherMath.mpas\n')
    for name, delta, fn in [('OwnMath', 3, 'Transform'), ('OtherMath', 9, 'Adjust')]:
        write(root/(name+'.mpas'), f'unit {name};\ninterface\nfunction {fn}(x:DWord):DWord;\n'
              f'implementation\nfunction {fn}(x:DWord):DWord;\nbegin Result:=x+{delta}; end;\nend.\n')
    first = 'OtherMath.Adjust' if other else 'OwnMath.Transform'
    write(root/'Probe.mpas', 'program Probe;\nuses OwnMath, OtherMath;\nvar Results: array[0..2] of DWord;\nbegin\n'
          f'  Results[0]:={first}(11);\n  Results[1]:=OtherMath.Adjust(23);\n'
          '  Results[2]:=$600D0099;\n  while True do;\nend.\n')


def run(root, out, unit, profile='debug'):
    stdout, stderr = StringIO(), StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        rc = apc.main(['mparm', '--profile', profile, '--output', str(out), '--fpc-settings',
                       '--emcl-unit', f'Vendor.emcl={unit}', '--', '-MSF', '-N', str(root/'Probe.mppar'),
                       'Vendor.emcl', 'Probe.mpas', 'OtherMath.mpas'])
    return rc, stdout.getvalue(), stderr.getvalue()


class OutputInputsTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        probe(self.root)
        self.out = self.root/'out'
        self.unit = self.out/'generated files'/'OwnMath.mpas'
        self.unit.parent.mkdir(parents=True)
        self.unit.write_bytes((self.root/'OwnMath.mpas').read_bytes())
        self.marker = self.out/'build-result.json'

    def previous(self, name='Probe.mppar'):
        project = self.root/'Probe.mppar'
        digest = sha256(project.read_bytes()).hexdigest()
        data = {'status': 'passed', 'elf': str(self.out/'Probe.elf'), 'sha256': sha256(b'bin').hexdigest(),
                'legacyProject': {'path': str(self.root/name), 'sha256': digest},
                'mparmInvocation': {'projectSha256': digest}}
        self.marker.write_bytes(json.dumps(data).encode())
        (self.out/'.build.lock').write_bytes(b'0')

    def reject(self):
        with patch.object(apc, 'build') as build:
            rc, stdout, stderr = run(self.root, self.out, self.unit)
        build.assert_not_called()
        self.assertEqual(rc, 1)
        self.assertNotIn('BUILD OK', stdout)
        self.assertIn('MPARM001: Pascal replacement for Vendor.emcl must be outside', stderr)
        self.assertIn(str(self.unit), stderr)
        self.assertNotIn('MPARM005', stderr)
        self.assertEqual(self.unit.read_bytes(), (self.root/'OwnMath.mpas').read_bytes())

    def test_retire_owned_result(self):
        self.previous()
        old = self.marker.read_bytes()
        self.reject()
        self.assertFalse(self.marker.exists())
        retired, = self.out.glob('build-result.*.invalid')
        self.assertEqual(retired.read_bytes(), old)

    def test_no_result_no_lock(self):
        self.reject()
        self.assertEqual(list(self.out.iterdir()), [self.unit.parent])

    def test_foreign_result(self):
        self.previous('Other.mppar')
        old = self.marker.read_bytes()
        self.reject()
        self.assertEqual(self.marker.read_bytes(), old)

    def test_busy_output(self):
        self.previous()
        old = self.marker.read_bytes()
        with apc.backend().project_lock(self.out):
            self.reject()
        self.assertEqual(self.marker.read_bytes(), old)

    def test_concurrent_new_result(self):
        from compat.mparm import parse_mparm
        self.previous()
        new = self.marker.read_bytes() + b'\n'

        def replace_marker(*args, **kwargs):
            result = parse_mparm(*args, **kwargs)
            self.marker.write_bytes(new)
            return result

        with patch('compat.mparm.parse_mparm', replace_marker):
            self.reject()
        self.assertEqual(self.marker.read_bytes(), new)

    def test_second_mapping_under_output(self):
        self.previous()
        other = self.root/'OtherMath.mpas'
        nested = self.unit.parent/'..'/self.unit.parent.name/self.unit.name
        stderr = StringIO()
        with patch.object(apc, 'build') as build, redirect_stderr(stderr):
            rc = apc.main(['mparm', '--output', str(self.out), '--fpc-settings',
                           '--emcl-unit', f'First.emcl={other}', '--emcl-unit', f'Second.emcl={nested}',
                           '--', '-MSF', '-N', str(self.root/'Probe.mppar'), 'First.emcl', 'Second.emcl',
                           'Probe.mpas', 'OtherMath.mpas'])
        build.assert_not_called()
        self.assertEqual(rc, 1)
        self.assertIn('MPARM001: Pascal replacement for Second.emcl must be outside', stderr.getvalue())
        self.assertNotIn('MPARM005', stderr.getvalue())
        self.assertFalse(self.marker.exists())

    def test_sibling_with_common_prefix_is_allowed(self):
        unit = self.root/'out-source'/'OwnMath.mpas'
        unit.parent.mkdir()
        unit.write_bytes(self.unit.read_bytes())
        with patch.object(apc, 'build') as build:
            rc, _, stderr = run(self.root, self.out, unit)
        self.assertEqual(rc, 0, stderr)
        self.assertEqual(build.call_args.args[1], [unit])


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    root = WORK/'inputs'
    probe(root)
    unit = root/'OwnMath.mpas'
    for profile in ('debug', 'release'):
        out = WORK/profile
        marker = out/'build-result.json'
        inside = out/'nested'/'OwnMath.mpas'
        inside.parent.mkdir(parents=True, exist_ok=True)
        inside.write_bytes(unit.read_bytes())
        hashes = []
        for iteration in range(2):
            rc, _, err = run(root, out, unit, profile)
            assert rc == 0 and 'MPARM005' in err, err
            old = marker.read_bytes()
            data = json.loads(old)
            mapping, = data['mparmInvocation']['vendorUnits']
            assert mapping['source'] == str(unit)
            assert mapping['sha256'] == sha256(unit.read_bytes()).hexdigest()
            asm = (out/'Probe.disasm.txt').read_text(encoding='ascii')
            calls = re.findall(r'\bbl\s+\w+\s+<([^>]+)>', asm)
            assert any(c.startswith('OWNMATH_$$_TRANSFORM') and c in mapping['linkedCalls'] for c in calls)
            assert any(c.startswith('OTHERMATH_$$_ADJUST') for c in calls)
            values, stats = arm_emulator.execute_target(out, 'Probe', 2, 0x600D0099, get_target('STM32F401CC'))
            assert values == [14, 32], values
            digest = sha256((out/'Probe.bin').read_bytes()).hexdigest()
            assert digest == data['sha256']
            hashes.append(digest)
            print(profile, iteration, values, stats['cpuModel'], digest)
            if iteration == 0:
                before = {p: p.read_bytes() for p in out.rglob('*') if p.is_file() and p != marker}
                rc, stdout, err = run(root, out, inside, profile)
                assert rc == 1 and 'MPARM001: Pascal replacement' in err, err
                assert not marker.exists() and 'BUILD OK' not in stdout
                changed = {p for p in out.rglob('*') if p.is_file()} - before.keys()
                archived, = changed
                assert archived.match('build-result.*.invalid') and archived.read_bytes() == old
                assert all(p.read_bytes() == b for p, b in before.items())
        assert hashes[0] == hashes[1]
        other = WORK/'unreferenced'
        probe(other, other=True)
        unused = WORK/(profile+'-unused')
        rc, stdout, err = run(other, unused, other/'OwnMath.mpas', profile)
        assert rc == 1 and 'No direct program call' in err, err
        assert 'BUILD OK' not in stdout and not (unused/'build-result.json').exists()
        duplicate = WORK/'duplicate'
        probe(duplicate)
        for name in ('Probe.mpas', 'OtherMath.mpas'):
            path = duplicate/name
            path.write_bytes(path.read_bytes().replace(b'Adjust', b'Transform'))
        conflict = WORK/(profile+'-conflict')
        rc, stdout, err = run(duplicate, conflict, duplicate/'OwnMath.mpas', profile)
        assert rc == 1 and 'MP028: Conflicting public CLI declarations' in err, err
        assert 'BUILD OK' not in stdout and not (conflict/'build-result.json').exists()
        print(profile, 'nested replacement, unused unit and duplicate declaration rejected')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
