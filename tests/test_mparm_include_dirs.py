"""Re-resolve active includes when a manifest search directory appears mid-build."""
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
import compat.armbuild as armbuild

WORK = ROOT/'build/mparm-stage-1040'
SOURCE = """program IncludeProbe;
{$IFDEF SkipBranch}
{$I Inactive.inc}
{$ENDIF}
{$I "Outer definitions.inc"}
var Results: array[0..2] of DWord;
function AddOffset(X: DWord): DWord;
begin Result := X + OffsetValue; end;
begin
  Results[0] := AddOffset(4);
  Results[1] := AddOffset(18);
  Results[2] := $600D0104;
  while True do;
end.
"""


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value.replace('\n', '\r\n').encode('ascii'))
    return path


def leaf(folder, value):
    return write(folder/'Value.inc', f'const OffsetValue = {value};\n')


def fixture(base, profile='debug', cli=False, local=False):
    project = write(base/'IncludeProbe.mppar', '[DEVICE]\nName=STM32F401CC\nClock=84000000\n'
                    '[FILES]\nFile0=IncludeProbe.mpas\n[SEARCH_PATH]\n'
                    'Path0=Appearing first\nPath1=Shared\nPath2=Active\nPath3=Appearing last\n')
    write(base/'IncludeProbe.mpas', SOURCE)
    write(base/'Shared/Outer definitions.inc', '{$INCLUDE Value.inc}\n')
    leaf(base/'Active', 3)
    if local:
        leaf(base/'Shared', 5)
    options = []
    if cli:
        leaf(base/'CLI', 7)
        options = ['-SP', str(base/'CLI')]
    return ['--profile', profile, '--', '-MSF', '-pSTM32F401CC', '-fo84', '-N', str(project),
            *options, 'IncludeProbe.mpas']


def build(out, args, change=None):
    original = armbuild.build
    stdout, stderr = StringIO(), StringIO()

    def observe(*params, **kwargs):
        result = original(*params, **kwargs)
        if change:
            change()
        return result

    with (patch.object(armbuild, 'build', observe), redirect_stdout(stdout), redirect_stderr(stderr)):
        status = apc.main(['mparm', '--output', str(out), *args])
    return status, stdout.getvalue(), stderr.getvalue()


class IncludeDirectoryTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.src = self.root/'src'
        self.out = self.root/'out'
        self.args = fixture(self.src)

    def reject(self, *, outer=False, sibling=False, same=False):
        folder = self.src/'Appearing first'
        if sibling:
            folder = self.root/'Sibling'
            manifest = self.src/'IncludeProbe.mppar'
            manifest.write_bytes(manifest.read_bytes().replace(b'Appearing first', b'../Sibling'))
        parent = self.src/('IncludeProbe.mpas' if outer else 'Shared/Outer definitions.inc')
        selected = self.src/('Shared/Outer definitions.inc' if outer else 'Active/Value.inc')
        new = folder/selected.name
        original = selected.read_bytes()
        read = apc._read_input

        def observe(path, records):
            result = read(path, records)
            if path == selected:
                folder.mkdir()
                if same or outer:
                    new.write_bytes(original)
                else:
                    leaf(folder, 9)
            return result

        with (patch.object(apc, '_read_input', observe),
              patch.object(apc, 'translate', side_effect=AssertionError('reached translation'))):
            status, stdout, stderr = build(self.out, self.args)
        self.assertEqual(status, 1, stderr)
        self.assertIn(f'MPARM006: Include selection changed in {parent}({5 if outer else 1})', stderr)
        self.assertIn(f'{selected} -> {new}', stderr)
        self.assertEqual(selected.read_bytes(), original)
        self.assertNotIn('BUILD OK', stdout)
        self.assertFalse((self.out/'build-result.json').exists())
        self.assertFalse((self.out/'generated').exists())

    def test_nested_include_in_new_manifest_directory(self):
        self.reject()

    def test_direct_include_has_its_own_line_number(self):
        self.reject(outer=True)

    def test_same_content_different_origin(self):
        self.reject(same=True)

    def test_new_configured_root_outside_source_directory(self):
        self.reject(sibling=True)

    def test_nonselected_files_are_not_opened(self):
        from compat.includes import IncludeResolver
        from compat.mparm import ActiveIncludes, ProjectSelection
        from compat.preprocessor import preprocess
        project = self.src/'IncludeProbe.mppar'
        inputs, flags, search, report = apc.build_inputs(project)
        selection = ProjectSelection((), tuple(flags))
        metadata = {'resolvedInputs': {}}
        loader = ActiveIncludes(IncludeResolver([self.src], search), apc._read_input, metadata)
        prepared = [preprocess(SOURCE, str(inputs[0]), include_loader=loader)]
        loader.bind_locations(prepared)
        hidden = write(self.src/'Appearing first/Inactive.inc', 'invalid\n')
        shadow = leaf(self.src/'Appearing last', 9)
        read = Path.read_bytes

        def guarded(path):
            self.assertNotIn(path, (hidden, shadow))
            return read(path)

        with patch.object(Path, 'read_bytes', guarded):
            loader.verify(source_roots=[self.src], search=selection.verify(report))
        self.assertEqual(len(loader.rows), 2)


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    WORK.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix='linked-', dir=WORK))
    print(run)
    for profile in ('debug', 'release'):
        for mode, folder, value in [('change', 'Appearing first', 9), ('lower', 'Active', 3),
                                    ('cli', 'CLI', 7), ('local', 'Shared', 5)]:
            base = run/profile/mode
            src = base/'src'
            args = fixture(src, profile, cli=mode in ('cli', 'local'), local=mode == 'local')
            parent = src/'Shared/Outer definitions.inc'
            old = src/'Active/Value.inc'
            first = src/'Appearing first'
            selected = src/folder/'Value.inc'

            def change():
                if mode == 'lower':
                    write(first/'Inactive.inc', 'invalid\n')
                    leaf(src/'Appearing last', 9)
                else:
                    leaf(first, 9)

            if mode == 'change':
                out = base/'rejected'
                status, stdout, stderr = build(out, args, change)
                assert status == 1 and f'MPARM006: Include selection changed in {parent}(1)' in stderr, stderr
                assert f'{old} -> {selected}' in stderr
                assert 'BUILD OK' not in stdout and not (out/'build-result.json').exists()
                for suffix in ('bin', 'hex', 'elf'):
                    assert not (out/f'IncludeProbe.{suffix}').exists()
                    assert len(list(out.glob(f'IncludeProbe.{suffix}.*.invalid'))) == 1
                print(profile, 'selection change rejected after linking')

            evidence = []
            for stage in ('accepted', 'replay'):
                out = base/stage
                if stage == 'accepted':
                    status, stdout, stderr = build(out, args, None if mode == 'change' else change)
                else:
                    proc = subprocess.run([sys.executable, '-B', str(ROOT/'apc.py'), 'mparm',
                                           '--output', str(out), *args], cwd=run, timeout=90,
                                          text=True, errors='replace', capture_output=True)
                    status, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
                assert status == 0, (stdout, stderr)
                data = json.loads((out/'build-result.json').read_bytes())
                info = data['mparmInvocation']
                args = [*info['driverArguments'], '--', *info['legacyArguments']]
                assert sha256(json.dumps(args, separators=(',', ':')).encode('ascii')).hexdigest() == info['argumentsSha256']
                assert data['profile'] == profile and data['compilerSha256'] == data['rtlCompilerSha256']
                expected = [(parent, src/'IncludeProbe.mpas'), (selected, parent)]
                assert info['resolvedInputs']['includes'] == [
                    dict(path=str(path), sha256=sha256(path.read_bytes()).hexdigest(), includedFrom=str(owner))
                    for path, owner in expected]
                asm = (out/'IncludeProbe.disasm.txt').read_text(encoding='ascii')
                assert len(re.findall(r'\bbl\s+\w+\s+<P\$INCLUDEPROBE_\$\$_ADDOFFSET', asm)) == 2
                binary = (out/'IncludeProbe.bin').read_bytes()
                assert sha256(binary).hexdigest() == data['sha256']
                values, stats = arm_emulator.execute_target(out, 'IncludeProbe', 2, 0x600D0104, get_target('STM32F401CC'))
                assert values == [4 + value, 18 + value], values
                evidence.append((info, asm, binary))
                print(profile, mode, stage, stats['cpuModel'], values, data['sha256'])
            assert evidence[0] == evidence[1]


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
