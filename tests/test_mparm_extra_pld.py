"""Pin each positional PLD lookup during compilation without changing replay arguments."""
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

WORK = ROOT/'build/mparm-stage-1112'
MAIN = """program ExtraProbe;
var Results: array[0..3] of DWord;
function ShiftValue(X: DWord): DWord;
begin
  {$IFDEF FirstFlag}
  Result := X + 10;
  {$ELSE}
  Result := X + 4;
  {$ENDIF}
end;
begin
  Results[0] := ShiftValue(3);
  Results[1] := ShiftValue(15);
  {$IFDEF BaseFlag}
  Results[2] := 71;
  {$ELSE}
  Results[2] := 0;
  {$ENDIF}
  Results[3] := $600D0111;
  while True do;
end.
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    return path


class Probe:
    def __init__(self, base, operand='Extra.pld'):
        self.base = base
        self.first = base/'First'
        self.second = base/'Second flags'
        self.last = base/'Last'
        self.first.mkdir(parents=True)
        self.last.mkdir()
        self.project = write(base/'ExtraProbe.mppar', '[DEVICE]\nName=STM32F401CC\nClock=84000000\n'
                             '[FILES]\nFile0=ExtraProbe.mpas\n[PLDS]\nFile0=Base.pld\n'
                             '[SEARCH_PATH]\nPath0=Manifest\n')
        write(base/'ExtraProbe.mpas', MAIN)
        self.fixed = write(base/'Manifest/Base.pld', 'BaseFlag\n')
        self.operand = operand
        self.active = write(self.second/operand, 'SecondFlag\n')

    def args(self, profile='debug', operands=None):
        items = [self.operand] if operands is None else list(map(str, operands))
        return ['--profile', profile, '--', '-MSF', '-pSTM32F401CC', '-fo84', '-N', str(self.project),
                *items, '-SP', str(self.first), '-SP'+str(self.second), '-SP', str(self.last), 'ExtraProbe.mpas']

    def appear(self, directory=None):
        return write((directory or self.first)/self.operand, 'FirstFlag\n')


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


def replay(info):
    args = [*info['driverArguments'], '--', *info['legacyArguments']]
    assert sha256(json.dumps(args, separators=(',', ':')).encode('ascii')).hexdigest() == info['argumentsSha256']
    return args


class ExtraPldTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.out = self.base/'out'

    def reject(self, probe, folder, *, operands=None, identical=False, before_lock=False):
        selected = probe.active.read_bytes()
        new = folder/probe.operand
        read = apc._read_input
        original = apc.build

        def appear():
            new.parent.mkdir(parents=True, exist_ok=True)
            if identical:
                new.write_bytes(selected)
            else:
                probe.appear(folder)

        def start(*args, **kwargs):
            if before_lock:
                appear()
            return original(*args, **kwargs)

        def observe(path, records):
            result = read(path, records)
            if path == probe.active and not before_lock:
                appear()
            return result

        with (patch.object(apc, '_read_input', observe), patch.object(apc, 'build', start),
              patch.object(apc, 'translate', side_effect=AssertionError('reached translation'))):
            status, stdout, stderr = build(self.out, probe.args(operands=operands))
        self.assertEqual(status, 1, stderr)
        self.assertIn(f'MPARM006: Additional PLD selection changed: {probe.active} -> {new}', stderr)
        self.assertEqual(probe.active.read_bytes(), selected)
        self.assertNotIn('BUILD OK', stdout)
        self.assertFalse((self.out/'build-result.json').exists())
        self.assertFalse((self.out/'generated').exists())

    def test_change_between_parse_and_lock(self):
        p = Probe(self.base/'src')
        self.reject(p, p.first, before_lock=True)

    def test_new_copy_in_project_root(self):
        p = Probe(self.base/'src')
        self.reject(p, p.base, identical=True)

    def test_relative_subdirectory_uses_full_operand(self):
        p = Probe(self.base/'src', 'subdir/Extra.pld')
        self.reject(p, p.first)

    def test_repeated_operand_after_pinned_path_is_still_checked(self):
        p = Probe(self.base/'src')
        self.reject(p, p.first, operands=[p.active, 'Base.pld', './Extra.pld', 'Extra.pld'])

    def test_project_without_declared_plds(self):
        p = Probe(self.base/'src')
        p.project.write_bytes(p.project.read_bytes().replace(b'[PLDS]\r\nFile0=Base.pld\r\n', b''))
        self.reject(p, p.first)

    def test_old_public_metadata_preserved(self):
        p = Probe(self.base/'src')
        args = p.args(operands=['Base.pld', p.operand])
        with patch.object(apc, 'build') as mocked:
            self.assertEqual(build(self.out, args)[0], 0)
            initial = mocked.call_args.kwargs['mparm']
            self.assertEqual(initial['definesPathChecks'], [{'index': 0, 'path': str(p.fixed)}])
            self.assertEqual(initial['legacyArguments'].count(str(p.active)), 1)
            self.assertNotIn(p.operand, initial['legacyArguments'])
            self.assertEqual(build(self.out, replay(initial))[0], 0)
            self.assertEqual(mocked.call_args.kwargs['mparm'], initial)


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
        for mode in ('first', 'root', 'lower', 'absolute', 'relative'):
            base = run/profile/mode
            p = Probe(base/'src')
            operands = {'absolute': [p.active], 'relative': [p.active.relative_to(p.base)]}.get(mode)
            args = p.args(profile, operands)
            folder = {'root': p.base, 'lower': p.last}.get(mode, p.first)
            changed = mode in ('first', 'root')
            selected = folder/p.operand if changed else p.active

            def change():
                p.appear(folder)

            if changed:
                out = base/'rejected'
                before = p.active.read_bytes()
                status, stdout, stderr = build(out, args, change)
                assert status == 1 and 'MPARM006: Additional PLD selection changed' in stderr, stderr
                assert f'{p.active} -> {selected}' in stderr
                assert p.active.read_bytes() == before and 'BUILD OK' not in stdout
                assert not (out/'build-result.json').exists()
                for suffix in ('bin', 'hex', 'elf'):
                    assert not (out/f'ExtraProbe.{suffix}').exists()
                    assert len(list(out.glob(f'ExtraProbe.{suffix}.*.invalid'))) == 1
                print(profile, mode, 'MPARM006 after linking')

            evidence = []
            for stage in ('accepted', 'replay'):
                out = base/stage
                if stage == 'accepted':
                    status, stdout, stderr = build(out, args, None if changed else change)
                else:
                    proc = subprocess.run([sys.executable, '-B', str(ROOT/'apc.py'), 'mparm',
                                           '--output', str(out), *args], cwd=run, timeout=90,
                                          text=True, errors='replace', capture_output=True)
                    status, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
                assert status == 0, (stdout, stderr)
                data = json.loads((out/'build-result.json').read_bytes())
                info = data['mparmInvocation']
                args = replay(info)
                assert data['profile'] == profile and data['compilerSha256'] == data['rtlCompilerSha256']
                assert info['legacyArguments'].count(str(selected)) == 1
                assert info['resolvedInputs']['definesFiles'] == data['preprocessing']['definesFiles'] == [
                    dict(path=str(path), sha256=sha256(path.read_bytes()).hexdigest()) for path in (p.fixed, selected)]
                asm = (out/'ExtraProbe.disasm.txt').read_text(encoding='ascii')
                assert len(re.findall(r'\bbl\s+\w+\s+<P\$EXTRAPROBE_\$\$_SHIFTVALUE', asm)) == 2
                binary = (out/'ExtraProbe.bin').read_bytes()
                assert sha256(binary).hexdigest() == data['sha256']
                values, stats = arm_emulator.execute_target(out, 'ExtraProbe', 3, 0x600D0111, get_target('STM32F401CC'))
                assert values == ([13, 25, 71] if changed else [7, 19, 71]), values
                evidence.append((info, asm, binary))
                print(profile, mode, stage, stats['cpuModel'], values, data['sha256'])
            assert evidence[0] == evidence[1]


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
