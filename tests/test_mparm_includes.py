"""Trace selected nested includes in the mPARM CLI with raw and text hashes."""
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
import compat.armbuild as armbuild
from compat.includes import IncludeResolver

WORK = ROOT / 'build/mparm-includes'


def write(path, text, encoding='ascii'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode(encoding))


def leaf(path, value, encoding='cp1251'):
    write(path, '// \u0416\n{$IFNDEF ReadValue}\n{$DEFINE ReadValue}\n' +
          f'const AddedValue = {value};\n' + '{$ENDIF}\n', encoding)


def probe(root):
    write(root / 'Nested.mppar', '[DEVICE]\nName=STM32F401CC\nClock=84000000\n[FILES]\nFile0=Nested.mpas\n')
    write(root / 'Nested.mpas', """program Nested;
{$IFDEF DisabledBranch}
{$I Hidden.inc}
{$ENDIF}
{$I "Outer file.inc"}
{$I "Outer file.inc"}
var Results: array[0..2] of DWord;
function Plus(X:DWord):DWord;
begin Result:=X+AddedValue; end;
begin
  Results[0]:=Plus(8);
  Results[1]:=Plus(30);
  Results[2]:=$600D0097;
  while True do;
end.
""")
    write(root / 'Shared/Outer file.inc', '// \u0416\n{$INCLUDE Value.inc}\n', 'utf-8-sig')
    leaf(root / 'One/Value.inc', 3)
    leaf(root / 'Two/Value.inc', 9, 'utf-8-sig')


def args(root, out, profile='debug', reverse=False):
    first, second = ('Two', 'One') if reverse else ('One', 'Two')
    return ['mparm', '--output', str(out), '--profile', profile, '--', '-MSF',
            '-N', str(root / 'Nested.mppar'), '-SP', str(root / 'Shared'),
            '-SP', str(root / first), '-SP', str(root / second), 'Nested.mpas']


def run(command):
    stdout, stderr = StringIO(), StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        status = apc.main(command)
    return status, stdout.getvalue(), stderr.getvalue()


def row(path, parent):
    return {'path': str(path), 'sha256': sha256(path.read_bytes()).hexdigest(),
            'includedFrom': str(parent)}


class IncludeTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        probe(self.root)
        self.outer = self.root / 'Shared/Outer file.inc'
        self.first = self.root / 'One/Value.inc'
        self.second = self.root / 'Two/Value.inc'
        self.source = self.root / 'Nested.mpas'
        self.out = self.root / 'output'

    def trace(self):
        from compat.mparm import ActiveIncludes
        from compat.preprocessor import preprocess
        metadata = {'resolvedInputs': {}}
        resolver = IncludeResolver([self.root], [self.outer.parent, self.first.parent, self.second.parent])
        loader = ActiveIncludes(resolver, apc._read_input, metadata)
        _, info = preprocess(self.source.read_text(), str(self.source), include_loader=loader)
        return loader, metadata['resolvedInputs']['includes'], info

    def test_selected_bytes_and_repeated_occurrences(self):
        loader, rows, info = self.trace()
        loader.verify()
        self.assertEqual(rows, [row(self.outer, self.source), row(self.first, self.outer)] * 2)
        for actual, old in zip(rows, info['includes'], strict=True):
            text, _ = apc.read_source(Path(actual['path']))
            self.assertEqual(old['sourceSha256'], sha256(text.encode()).hexdigest())
            self.assertNotEqual(old['sourceSha256'], actual['sha256'])

    def test_untracked_resolver_contract(self):
        resolver = IncludeResolver([self.root], [self.outer.parent, self.first.parent])
        for parent, path in [(self.source, self.outer), (self.outer, self.first)]:
            self.assertEqual(resolver.resolve_path(parent, path.name), path)
            self.assertEqual(resolver(parent, path.name), (str(path), apc.read_source(path)[0]))

    def test_skipped_and_shadowed_not_opened(self):
        forbidden = {self.second, self.root / 'Hidden.inc'}
        original = Path.read_bytes

        def guarded(path):
            if path in forbidden:
                raise AssertionError(f'Unexpected read: {path}')
            return original(path)

        write(self.root / 'Hidden.inc', 'invalid')
        with patch.object(Path, 'read_bytes', guarded):
            loader, _, _ = self.trace()
            loader.verify()

    def test_higher_priority_appears(self):
        loader, _, _ = self.trace()
        leaf(self.outer.parent / 'Value.inc', 3)
        with self.assertRaisesRegex(ValueError, 'MPARM006: Include selection changed'):
            loader.verify()

    def test_disappearance_with_fallback(self):
        loader, _, _ = self.trace()
        self.first.unlink()
        with self.assertRaisesRegex(ValueError, 'MPARM006: Include selection changed'):
            loader.verify()

    def test_disappearance_without_fallback(self):
        loader, _, _ = self.trace()
        self.outer.unlink()
        with self.assertRaisesRegex(ValueError, 'MPARM006: Cannot resolve include'):
            loader.verify()

    def test_cli_temporary_encoding_change_between_reads(self):
        original = apc.read_source
        reads = []
        before = self.first.read_bytes()

        def read(path):
            if path == self.first:
                reads.append(path)
                if len(reads) == 2:
                    try:
                        leaf(path, 3, 'utf-8-sig')
                        return original(path)
                    finally:
                        path.write_bytes(before)
            return original(path)

        with (patch.object(apc, 'read_source', side_effect=read),
              patch('compat.rtl.ensure_compact_rtl', side_effect=AssertionError('reached compiler'))):
            status, stdout, stderr = run(args(self.root, self.out))
        self.assertEqual(self.first.read_bytes(), before)
        self.assertEqual(len(reads), 2)
        self.assertEqual(status, 1)
        self.assertIn('MPARM006: Include changed between reads', stderr)
        self.assertIn(str(self.first), stderr)
        self.assertNotIn('BUILD OK', stdout)
        self.assertFalse((self.out / 'build-result.json').exists())

    def test_cli_cycle_diagnostic_preserved(self):
        write(self.first, '{$I "Outer file.inc"}')
        status, _, stderr = run(args(self.root, self.out))
        self.assertEqual(status, 1)
        self.assertIn('PP005', stderr)
        self.assertIn('cycle', stderr)
        self.assertFalse((self.out / 'build-result.json').exists())


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    link = armbuild.build
    for profile in ('debug', 'release'):
        images = {}
        for mode, value in [('first', 3), ('reverse', 9), ('local', 5), ('inactive', 3),
                            ('change', None), ('encoding', None), ('retarget', None)]:
            root = WORK / 'cases' / profile / mode
            out = WORK / 'linked' / profile / mode
            probe(root)
            outer = root / 'Shared/Outer file.inc'
            local = outer.parent / 'Value.inc'
            selected = root / ('Two' if mode == 'reverse' else 'One') / 'Value.inc'
            if mode == 'local':
                leaf(local, value)
                selected = local
            if mode == 'retarget':
                assert not local.exists()
            if mode == 'inactive':
                write(root / 'Hidden.inc', 'invalid source')

            def observed(cfg, profile, backend):
                result = link(cfg, profile, backend)
                if mode == 'change':
                    leaf(selected, 9)
                elif mode == 'encoding':
                    leaf(selected, 3, 'utf-8-sig')
                elif mode == 'retarget':
                    leaf(local, 3)
                elif mode == 'inactive':
                    write(root / 'Hidden.inc', 'changed')
                    leaf(root / 'Two/Value.inc', 12)
                return result

            try:
                with patch.object(armbuild, 'build', side_effect=observed):
                    status, stdout, stderr = run(args(root, out, profile, reverse=mode == 'reverse'))
            finally:
                if mode == 'retarget':
                    local.unlink(missing_ok=True)
            marker = out / 'build-result.json'
            if value is None:
                assert status == 1 and 'MPARM006:' in stderr, stderr
                assert not marker.exists() and 'BUILD OK' not in stdout
                assert not (out / 'Nested.bin').exists()
                assert any(out.glob('Nested.bin.*.invalid'))
                print(profile, mode, 'MPARM006 after linking')
                continue
            assert status == 0, (stdout, stderr)
            data = json.loads(marker.read_bytes())
            assert data['profile'] == profile
            assert data['mparmInvocation']['resolvedInputs']['includes'] == [
                row(outer, root / 'Nested.mpas'), row(selected, outer)] * 2
            asm = (out / 'Nested.disasm.txt').read_text(encoding='ascii')
            assert len(re.findall(r'\bbl\s+\w+\s+<[^>]*PLUS', asm)) == 2
            values, stats = arm_emulator.execute_target(out, 'Nested', 2, 0x600D0097, get_target('STM32F401CC'))
            assert values == [8 + value, 30 + value], values
            images[mode] = (out / 'Nested.bin').read_bytes()
            assert sha256(images[mode]).hexdigest() == data['sha256']
            print(profile, mode, stats['cpuModel'], values, data['sha256'])
        assert images['first'] == images['inactive']


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
