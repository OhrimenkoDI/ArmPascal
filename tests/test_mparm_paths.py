"""Verify explicit mPARM operands against the real project source search order."""
from contextlib import redirect_stdout, redirect_stderr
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
from compat.mparm import parse_mparm

WORK = ROOT / 'build/mparm-next'


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))


def variant(folder, delta):
    write(folder / 'OffsetUnit.mpas', 'unit OffsetUnit;\ninterface\nfunction AddValue(x:DWord):DWord;\n'
          f'implementation\nfunction AddValue(x:DWord):DWord;\nbegin Result:=x+{delta}; end;\nend.\n')


def probe(root):
    write(root / 'Input Paths.mppar', '[DEVICE]\nName=STM32F401CC\nClock=84000000\n'
          '[FILES]\nFile0=FileProbe.mpas\nFile1=OffsetUnit.mpas\n[SEARCH_PATH]\nPath0=Second\n')
    write(root / 'FileProbe.mpas', """program FileProbe;
uses OffsetUnit;
var Results: array[0..2] of DWord;
begin
  Results[0] := AddValue(11);
  Results[1] := AddValue(23);
  Results[2] := $600D0098;
  while True do;
end.
""")
    variant(root / 'First location', 3)
    variant(root / 'Second', 9)


def arguments(root, operand, *, reverse=False, configured=False):
    first, second = root / 'First location', root / 'Second'
    if reverse:
        first, second = second, first
    paths = [] if configured else ['-SP', str(first), '-SP' + str(second)]
    return ['-MSF', '-pSTM32F401CC', '-fo84', '-N' + str(root / 'Input Paths.mppar'),
            *paths, 'FileProbe.mpas', str(operand)]


def run(root, out, operand, profile='debug', **kwargs):
    stdout, stderr = StringIO(), StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        status = apc.main(['mparm', '--profile', profile, '--output', str(out),
                           '--', *arguments(root, operand, **kwargs)])
    return status, stdout.getvalue(), stderr.getvalue()


class PositionalPathTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        probe(self.root)
        self.first = self.root / 'First location/OffsetUnit.mpas'
        self.second = self.root / 'Second/OffsetUnit.mpas'
        self.main = self.root / 'FileProbe.mpas'
        self.out = self.root / 'out'

    def test_explicit_and_project_relative_selected_file(self):
        for arg in (self.first, self.first.relative_to(self.root).as_posix()):
            with self.subTest(arg=arg):
                *_, info = parse_mparm(arguments(self.root, arg))
                self.assertEqual(info['sourcePathChecks'], [{'index': 1, 'path': str(self.first)}])
                self.assertEqual(info['positionalSources'][1], str(arg))

    def test_logical_name_remains_a_search_operand(self):
        for arg in ('OffsetUnit.mpas', './OffsetUnit.mpas'):
            *_, info = parse_mparm(arguments(self.root, arg))
            self.assertNotIn('sourcePathChecks', info)

    def test_missing_absolute_and_shadowed_paths_report_both_files(self):
        for wrong in (self.root / 'OffsetUnit.mpas', self.second, 'Second/OffsetUnit.mpas'):
            with self.subTest(wrong=wrong), patch.object(apc, 'build') as build:
                status, _, error = run(self.root, self.out, wrong)
                self.assertEqual(status, 1)
                self.assertIn('MPARM001: Positional Pascal path', error)
                self.assertIn(str((self.root / wrong).resolve()), error)
                self.assertIn(str(self.first), error)
                build.assert_not_called()
                self.assertFalse((self.out / 'build-result.json').exists())

    def test_actual_project_root_shadows_both_search_directories(self):
        variant(self.root, 15)
        local = self.root / 'OffsetUnit.mpas'
        *_, info = parse_mparm(arguments(self.root, local))
        self.assertEqual(info['sourcePathChecks'][0]['path'], str(local))
        with self.assertRaisesRegex(ValueError, 'selected project source'):
            parse_mparm(arguments(self.root, self.first))

    def test_configured_search_path_and_cli_precedence(self):
        *_, info = parse_mparm(arguments(self.root, self.second, configured=True))
        self.assertEqual(info['sourcePathChecks'][0]['path'], str(self.second))
        with self.assertRaisesRegex(ValueError, 'selected project source'):
            parse_mparm(arguments(self.root, self.second))

    def test_excluded_unit_does_not_shift_retained_positions(self):
        project = self.root / 'Input Paths.mppar'
        project.write_bytes(project.read_bytes().replace(
            b'File1=OffsetUnit.mpas', b'File1=Unused.mpas\r\nFile2=OffsetUnit.mpas'))
        for full in (True, False):
            args = arguments(self.root, self.first)
            if full:
                args.insert(-1, 'Unused.mpas')
            *_, info = parse_mparm(args, exclude_units=['Unused.mpas'])
            self.assertEqual(info['sourcePathChecks'], [{'index': 1, 'path': str(self.first)}])

    def test_explicit_main_and_reversed_order(self):
        args = arguments(self.root, self.first)
        args[-2] = str(self.main)
        *_, info = parse_mparm(args)
        self.assertEqual(info['sourcePathChecks'][0], {'index': 0, 'path': str(self.main)})
        args[-2:] = args[-2:][::-1]
        with self.assertRaisesRegex(ValueError, 'must match the order'):
            parse_mparm(args)

    def test_selection_rechecked_under_lock(self):
        original = apc.build

        def shadow(*args, **kwargs):
            variant(self.root, 15)
            return original(*args, **kwargs)

        with (patch.object(apc, 'build', side_effect=shadow),
              patch.object(apc, 'build_locked', side_effect=AssertionError('reached translation'))):
            status, stdout, stderr = run(self.root, self.out, self.first)
        self.assertEqual(status, 1)
        self.assertIn('selected project source', stderr)
        self.assertIn(str(self.first), stderr)
        self.assertIn(str(self.root / 'OffsetUnit.mpas'), stderr)
        self.assertNotIn('BUILD OK', stdout)
        self.assertFalse((self.out / 'build-result.json').exists())


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    root = WORK / 'inputs'
    probe(root)
    first, second = root / 'First location/OffsetUnit.mpas', root / 'Second/OffsetUnit.mpas'
    for profile in ('debug', 'release'):
        images = {}
        for label, token, selected, options in [
            ('bare', 'OffsetUnit.mpas', first, {}),
            ('exact', first, first, {}),
            ('relative', 'First location/OffsetUnit.mpas', first, {}),
            ('reverse', second, second, {'reverse': True}),
            ('configured', second, second, {'configured': True}),
        ]:
            out = WORK / 'linked' / profile / label
            status, stdout, stderr = run(root, out, token, profile, **options)
            assert status == 0, (stdout, stderr)
            data = json.loads((out / 'build-result.json').read_bytes())
            assert data['profile'] == profile
            info = data['mparmInvocation']
            assert info['positionalSources'][1] == str(token)
            assert data['legacyProject']['sources'][1] == str(selected)
            assert info['resolvedInputs']['sources'][1] == {
                'path': str(selected), 'sha256': sha256(selected.read_bytes()).hexdigest()}
            if label != 'bare':
                assert info['sourcePathChecks'] == [{'index': 1, 'path': str(selected)}]
            asm = (out / 'FileProbe.disasm.txt').read_text(encoding='ascii')
            assert len(re.findall(r'\bbl\s+\w+\s+<OFFSETUNIT_\$\$_ADDVALUE', asm)) == 2
            values, stats = arm_emulator.execute_target(out, 'FileProbe', 2, 0x600D0098,
                                                        get_target('STM32F401CC'))
            assert values == ([14, 26] if selected == first else [20, 32])
            image = (out / 'FileProbe.bin').read_bytes()
            assert sha256(image).hexdigest() == data['sha256']
            images[label] = image, asm
            print(profile, label, stats['cpuModel'], values, data['sha256'], data['rtlFingerprint'][:16])
        assert images['bare'] == images['exact'] == images['relative']
        assert images['reverse'] == images['configured']
        # A bad operand must not leave the preceding success at its public location.
        out = WORK / 'linked' / profile / 'retire'
        assert run(root, out, first, profile)[0] == 0
        marker = out / 'build-result.json'
        previous = marker.read_bytes()
        status, stdout, stderr = run(root, out, root / 'OffsetUnit.mpas', profile)
        assert status == 1 and 'MPARM001' in stderr and 'BUILD OK' not in stdout
        assert not marker.exists() and any(p.read_bytes() == previous for p in out.glob('build-result.*.invalid'))
        print(profile, 'stale result retired')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
