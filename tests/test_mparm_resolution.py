"""Trace selected Pascal/PLD inputs, including collisions across mPARM -SP roots."""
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
sys.path.insert(0, str(ROOT / 'tests'))
import apc
from compat import preprocessor

WORK = ROOT / 'build/mparm-resolution'


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))


def variants(folder, delta, factor, flag):
    write(folder / 'Flags.pld', flag + '\n')
    for unit, name, expr in [('Choice', 'Adjust', f'X + {delta}'), ('OwnMath', 'Scale', f'X * {factor}')]:
        write(folder / (unit + '.mpas'), f'unit {unit};\ninterface\nfunction {name}(X:DWord):DWord;\n'
              f'implementation\nfunction {name}(X:DWord):DWord;\nbegin Result := {expr}; end;\nend.\n')


def probe(root):
    write(root / 'Pick.mppar', '[DEVICE]\nName=STM32F401CC\nClock=84000000\n'
          '[FILES]\nFile0=Pick.mpas\nFile1=Choice.mpas\nFile2=OwnMath.mpas\n[PLDS]\nFile0=Flags.pld\n')
    write(root / 'Pick.mpas', """program Pick;
uses Choice, OwnMath;
var Results: array[0..3] of DWord;
begin
  Results[0] := Adjust(10);
  Results[1] := Scale(6);
  {$IFDEF FirstFlag}
  Results[2] := 101;
  {$ELSE}
  Results[2] := 202;
  {$ENDIF}
  Results[3] := $600D0096;
  while True do;
end.
""")
    variants(root / 'One', 3, 2, 'FirstFlag')
    variants(root / 'Two', 9, 5, 'SecondFlag')


def args(root, output, first, second, *, own=None, profile='debug'):
    return ['mparm', '--output', str(output), '--profile', profile, '--fpc-settings',
            '--emcl-unit', f"Scale.emcl={own or first / 'OwnMath.mpas'}", '--', '-MSF',
            '-N', str(root / 'Pick.mppar'), '-SP', str(first), '-SP', str(second),
            'Flags.pld', 'Scale.emcl', 'Pick.mpas', 'Choice.mpas', 'OwnMath.mpas']


def run_case(root, out, change=None, profile='debug'):
    first, second = root / 'One', root / 'Two'
    original_flags, original_source = preprocessor.flags_from_pld, apc.read_source

    def change_flags(text, filename):
        result = original_flags(text, filename)
        if change == 'pld':
            Path(filename).write_bytes((second / 'Flags.pld').read_bytes())
        return result

    def load_source(path):
        if change == 'unit' and path == first / 'OwnMath.mpas':
            # Simulate another writer restoring a file while translation is in progress.
            original = path.read_bytes()
            try:
                path.write_bytes((second / path.name).read_bytes())
                return original_source(path)
            finally:
                path.write_bytes(original)
        return original_source(path)

    stdout, stderr = StringIO(), StringIO()
    with (patch.object(preprocessor, 'flags_from_pld', side_effect=change_flags),
          patch.object(apc, 'read_source', side_effect=load_source),
          redirect_stdout(stdout), redirect_stderr(stderr)):
        status = apc.main(args(root, out, first, second, profile=profile))
    return status, stdout.getvalue(), stderr.getvalue()


def record(path):
    return {'path': str(path), 'sha256': sha256(path.read_bytes()).hexdigest()}


class ResolutionTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        probe(self.root)
        self.out = self.root / 'out'
        self.out.mkdir()
        self.marker = self.out / 'build-result.json'
        self.marker.write_text('{"status":"passed"}')

    def test_digest_round_trip_includes_bom_and_crlf(self):
        path = self.root / 'One/Choice.mpas'
        for data in (b'// \xcf\xf0\xe8\xe2\xe5\xf2\r\n', b'\xef\xbb\xbf// \xd0\x90\r\n',
                     b'\xef\xbb\xbf\xef\xbb\xbf// second BOM\n'):
            with self.subTest(data=data):
                path.write_bytes(data)
                rows = []
                apc._read_input(path, rows)
                self.assertEqual(rows, [record(path)])

    def test_pld_changed_after_parsing(self):
        with patch('compat.rtl.ensure_compact_rtl', side_effect=AssertionError('reached compiler')):
            status, stdout, stderr = run_case(self.root, self.out, 'pld')
        self.assertEqual(status, 1)
        self.assertIn('MPARM006:', stderr)
        self.assertIn(str(self.root / 'One/Flags.pld'), stderr)
        self.assertNotIn('BUILD OK', stdout)
        self.assertFalse(self.marker.exists())

    def test_replacement_changed_only_while_reading(self):
        path = self.root / 'One/OwnMath.mpas'
        original = path.read_bytes()
        with patch('compat.rtl.ensure_compact_rtl', side_effect=AssertionError('reached compiler')):
            status, stdout, stderr = run_case(self.root, self.out, 'unit')
        self.assertEqual(original, path.read_bytes())
        self.assertEqual(status, 1)
        self.assertIn('MPARM006:', stderr)
        self.assertIn('--emcl-unit', stderr)
        self.assertIn(str(path), stderr)
        self.assertNotIn('BUILD OK', stdout)
        self.assertFalse(self.marker.exists())

    def test_lower_priority_replacement_conflicting_with_listed_unit(self):
        one, two = self.root / 'One', self.root / 'Two'
        stderr = StringIO()
        with (redirect_stderr(stderr), redirect_stdout(StringIO()),
              patch.object(apc, 'build_locked', side_effect=AssertionError('reached compiler'))):
            status = apc.main(args(self.root, self.out, one, two, own=two / 'OwnMath.mpas'))
        self.assertEqual(status, 1)
        self.assertIn('conflicts with retained project source', stderr.getvalue())
        for folder in (one, two):
            self.assertIn(str(folder / 'OwnMath.mpas'), stderr.getvalue())
        self.assertFalse(self.marker.exists())

    def late_change(self, path, *, remove=False):
        def link(cfg, profile, backend):
            for suffix in ('bin', 'hex', 'elf'):
                (self.out / f'Pick.{suffix}').write_bytes(b'test image')
            if remove:
                path.unlink()
            else:
                path.write_bytes(path.read_bytes() + b'\r\n')
            print('BUILD OK')
            return {}

        with (patch('compat.rtl.ensure_compact_rtl', return_value=self.root),
              patch('compat.compiler_identity.identify', return_value={}),
              patch('compat.compiler_identity.compiler_version', return_value='3.2.2'),
              patch('compat.armbuild.build', side_effect=link)):
            status, stdout, stderr = run_case(self.root, self.out)
        self.assertEqual(status, 1)
        self.assertIn('MPARM006:', stderr)
        self.assertIn(str(path), stderr)
        self.assertNotIn('BUILD OK', stdout)
        self.assertFalse(self.marker.exists())
        for suffix in ('bin', 'hex', 'elf'):
            self.assertFalse((self.out / f'Pick.{suffix}').exists())
            self.assertEqual(len(list(self.out.glob(f'Pick.{suffix}.*.invalid'))), 1)

    def test_project_changed_before_publication(self):
        self.late_change(self.root / 'Pick.mppar')

    def test_pld_removed_before_publication(self):
        self.late_change(self.root / 'One/Flags.pld', remove=True)

    def test_listed_unit_changed_before_publication(self):
        self.late_change(self.root / 'One/Choice.mpas')

    def test_main_changed_before_publication(self):
        self.late_change(self.root / 'Pick.mpas')


def check_linked():
    import arm_emulator
    import compat.armbuild as armbuild
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    link = armbuild.build
    for profile in ('debug', 'release'):
        images = {}
        for mode, expected in [('first', [13, 12, 101]), ('second', [19, 30, 202]),
                               ('root', [14, 42, 101]), ('additional', [13, 30, 101]),
                               ('shadow', [13, 12, 101]), ('changed', None)]:
            root = WORK / 'cases' / mode
            probe(root)
            one, two = root / 'One', root / 'Two'
            first, second = (two, one) if mode == 'second' else (one, two)
            selected = first
            if mode == 'root':
                variants(root, 4, 7, 'FirstFlag')
                selected = root
            own = selected / 'OwnMath.mpas'
            if mode == 'additional':
                manifest = root / 'Pick.mppar'
                manifest.write_bytes(manifest.read_bytes().replace(b'File2=OwnMath.mpas\r\n', b''))
                own = two / 'OwnMath.mpas'
            out = WORK / 'linked' / profile / mode
            command = args(root, out, first, second, own=own, profile=profile)
            if mode == 'additional':
                command.pop()

            def observed(cfg, profile, backend):
                result = link(cfg, profile, backend)
                if mode in ('changed', 'shadow'):
                    path = (first if mode == 'changed' else second) / 'Choice.mpas'
                    path.write_bytes(path.read_bytes() + b'\r\n')
                return result

            stdout, stderr = StringIO(), StringIO()
            with (patch.object(armbuild, 'build', side_effect=observed),
                  redirect_stdout(stdout), redirect_stderr(stderr)):
                status = apc.main(command)
            marker = out / 'build-result.json'
            if expected is None:
                assert status == 1 and 'MPARM006:' in stderr.getvalue(), stderr.getvalue()
                assert not marker.exists() and 'BUILD OK' not in stdout.getvalue()
                assert not (out / 'Pick.bin').exists()
                print(profile, mode, 'MPARM006 after linking')
                continue
            assert status == 0, (stderr.getvalue(), stdout.getvalue())
            data = json.loads(marker.read_bytes())
            info = data['mparmInvocation']
            resolved = info['resolvedInputs']
            sources = [root / 'Pick.mpas', selected / 'Choice.mpas', own]
            pld = selected / 'Flags.pld'
            assert resolved['sources'] == [record(path) for path in sources]
            assert resolved['definesFiles'] == data['preprocessing']['definesFiles'] == [record(pld)]
            assert str(pld) in info['legacyArguments']
            assert info['vendorUnits'][0]['sha256'] == record(own)['sha256']
            assert data['legacyProject']['additionalSources'] == ([str(own)] if mode == 'additional' else [])
            asm = (out / 'Pick.disasm.txt').read_text(encoding='ascii')
            for routine in ('CHOICE_$$_ADJUST', 'OWNMATH_$$_SCALE'):
                assert len(re.findall(r'\bbl\s+\w+\s+<' + re.escape(routine), asm)) == 1
            values, stats = arm_emulator.execute_target(out, 'Pick', 3, 0x600D0096, get_target('STM32F401CC'))
            assert values == expected, values
            images[mode] = (out / 'Pick.bin').read_bytes()
            assert sha256(images[mode]).hexdigest() == data['sha256']
            print(profile, mode, stats['cpuModel'], values, data['sha256'])
        assert images['first'] == images['shadow']


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
