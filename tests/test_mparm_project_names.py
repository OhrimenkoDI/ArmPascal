"""Verify Windows mPARM path selection where casefold expands one name into another."""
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
sys.path.insert(0, str(ROOT/'tests'))
import apc
from compat.mparm import parse_mparm
from compat.project import build_inputs

WORK = ROOT/'build/mparm-stage-1132'
ORIGINAL = 'Grosse/StepUnit.mpas'
OTHER = 'Gro\u00dfe/StepUnit.mpas'
EXTRA = 'Third/StepUnit.mpas'


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))


class Probe:
    def __init__(self, base, target='STM32F401CC'):
        self.base = base
        self.project = base/'Names.mppar'
        self.target = target
        write(self.project, f'[DEVICE]\nName={target}\nClock=84000000\n'
              f'[FILES]\nFile0=Names.mpas\nFile1={ORIGINAL}\n')
        write(base/'Names.mpas', """program Names;
uses StepUnit;
var Results: array[0..2] of DWord;
begin
  Results[0] := Step(12);
  Results[1] := Step(19);
  Results[2] := $600D0113;
  while True do;
end.
""")
        for path, offset in ((ORIGINAL, 2), (OTHER, 5), (EXTRA, 8)):
            write(base/path, f"""unit StepUnit;
interface
function Step(X: DWord): DWord;
implementation
function Step(X: DWord): DWord;
begin Result := X * 3 + {offset}; end;
end.
""")

    def legacy(self, operand):
        return ['-MSF', '-N'+str(self.project), '-P'+self.target, '-FO84', 'Names.mpas', operand]

    def command(self, out, *, command='mparm', profile='debug', operand=ORIGINAL,
                excluded=None, replace=None):
        args = [command, '--profile', profile, '--output', str(out)]
        if excluded:
            args.extend(['--exclude-unit', excluded])
        if command == 'build':
            if replace:
                args.extend(['--unit', str(self.base/replace)])
            return [*args, str(self.project)]
        if replace:
            args.extend(['--fpc-settings', '--emcl-unit', 'Step.emcl='+str(self.base/replace)])
        return [*args, '--', *self.legacy(operand), *(['STEP.EMCL'] if replace else [])]


def run(args):
    stdout, stderr = StringIO(), StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        status = apc.main(args)
    return status, stdout.getvalue(), stderr.getvalue()


class ProjectNamesTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.p = Probe(Path(tmp.name)/'input')
        self.out = Path(tmp.name)/'out'

    def reject(self, text, **kwargs):
        with patch.object(apc, 'build_locked', side_effect=AssertionError('unexpected translation')):
            status, stdout, stderr = run(self.p.command(self.out, **kwargs))
        self.assertEqual(status, 1)
        self.assertIn(text, stderr)
        self.assertNotIn('BUILD OK', stdout)
        self.assertFalse((self.out/'build-result.json').exists())
        return stderr

    def test_different_directories_are_not_a_logical_match(self):
        self.assertFalse((self.p.base/ORIGINAL).samefile(self.p.base/OTHER))
        for spelling in (OTHER, OTHER.replace('/', '\\'), './'+OTHER):
            with self.subTest(spelling=spelling):
                error = self.reject('MPARM001: Positional Pascal path', operand=spelling)
                for name in (ORIGINAL, OTHER):
                    self.assertIn(str(self.p.base/name), error)

    def test_wrong_exclusion_is_not_applied_to_another_file(self):
        for command in ('mparm', 'build'):
            with self.subTest(command=command):
                error = self.reject('PROJ001:', command=command, excluded=OTHER, replace=EXTRA)
                self.assertIn('--exclude-unit must match a listed unit', error)
                self.assertIn(OTHER, error)

    def test_excluded_operand_still_checked(self):
        self.reject('MPARM001: Positional Pascal files must match the order',
                    operand=OTHER, excluded=ORIGINAL, replace=EXTRA)

    def test_distinct_replacement_and_same_file_guard(self):
        for command in ('mparm', 'build'):
            args = self.p.command(self.out, command=command, excluded=ORIGINAL, replace=OTHER)
            with self.subTest(command=command), patch.object(apc, 'build_locked', return_value={}) as build:
                self.assertEqual(run(args)[0], 0)
                self.assertEqual(build.call_args.args[0], [self.p.base/'Names.mpas', self.p.base/OTHER])
        self.reject('cannot also be excluded', excluded=ORIGINAL, replace=ORIGINAL)

    def test_hardlink_cannot_reintroduce_the_exclusion(self):
        alias = self.p.base/'Alias/StepUnit.mpas'
        alias.parent.mkdir()
        alias.hardlink_to(self.p.base/ORIGINAL)
        for command in ('mparm', 'build'):
            with self.subTest(command=command):
                self.reject('reintroduces excluded unit', command=command, excluded=ORIGINAL,
                            replace=alias.relative_to(self.p.base))

    def test_slashes_dot_and_ordinary_case(self):
        spelling = './'+ORIGINAL.upper().replace('/', '\\')
        *_, info = parse_mparm(self.p.legacy(spelling))
        self.assertNotIn('sourcePathChecks', info)
        *_, project = build_inputs(self.p.project, [spelling])
        self.assertEqual(project['excludedUnits'], [ORIGINAL])
        with self.assertRaisesRegex(ValueError, 'duplicate --exclude-unit selection'):
            build_inputs(self.p.project, [ORIGINAL, spelling])

    def test_two_entries_are_excluded_independently(self):
        project = self.p.project
        text = project.read_bytes().decode('ascii') + f'File2={OTHER}\r\n'
        project.write_bytes(text.encode('utf-8-sig'))
        for drop, keep in ((OTHER, ORIGINAL), (ORIGINAL, OTHER)):
            with self.subTest(drop=drop):
                paths, _, _, meta = build_inputs(project, [drop])
                self.assertEqual(paths, [self.p.base/'Names.mpas', self.p.base/keep])
                self.assertEqual(meta['excludedUnits'], [drop])
                *_, info = parse_mparm(self.p.legacy(keep), exclude_units=[drop])
                self.assertEqual(info['positionalSources'], ['Names.mpas', keep])
        paths, _, _, meta = build_inputs(project, [ORIGINAL, OTHER])
        self.assertEqual(paths, [self.p.base/'Names.mpas'])
        self.assertEqual(meta['excludedUnits'], [ORIGINAL, OTHER])

    def test_other_casefold_expansions(self):
        for declared, other in (('office', 'o\ufb03ce'), ('mass', 'ma\u00df'), ('fast', 'fa\ufb06')):
            with self.subTest(declared=declared):
                name = declared+'/StepUnit.mpas'
                write(self.p.base/name, 'unit StepUnit; interface implementation end.\n')
                write(self.p.project, '[DEVICE]\nName=STM32F401CC\nClock=84000000\n'
                      f'[FILES]\nFile0=Names.mpas\nFile1={name}\n')
                with self.assertRaisesRegex(ValueError, 'must match a listed unit'):
                    build_inputs(self.p.project, [other+'/StepUnit.mpas'])


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()

    def cli(args):
        result = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(ROOT/'apc.py'), *args],
                                cwd=ROOT, timeout=90, capture_output=True, encoding='utf-8')
        return result.returncode, result.stdout, result.stderr

    WORK.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix='linked-', dir=WORK))
    print(root)
    for target in ('STM32F401CC', 'STM32F401RC'):
        p = Probe(root/target/'input', target)
        assert not (p.base/ORIGINAL).samefile(p.base/OTHER)
        if sys.platform == 'win32':
            assert (p.base/ORIGINAL).samefile(p.base/ORIGINAL.upper())
        inputs = {path: path.read_bytes() for path in p.base.rglob('*') if path.is_file()}
        for profile in ('debug', 'release'):
            images = {}
            for command in ('mparm', 'build'):
                out = root/target/profile/command
                marker = out/'build-result.json'

                def invoke(**kwargs):
                    return p.command(out, command=command, profile=profile, **kwargs)

                def reject(args, diagnostic):
                    status, stdout, stderr = cli(args)
                    assert status == 1 and diagnostic in stderr, stderr
                    assert 'BUILD OK' not in stdout and not marker.exists()

                def accept(args, replacement):
                    status, _, stderr = cli(args)
                    assert status == 0, stderr
                    data = json.loads(marker.read_bytes())
                    assert data['target'] == target and data['profile'] == profile
                    assert data['compilerSha256'] == data['rtlCompilerSha256']
                    project = data['legacyProject']
                    selected = p.base/(OTHER if replacement else ORIGINAL)
                    assert project['excludedUnits'] == ([ORIGINAL] if replacement else [])
                    assert project['sources'] + project['additionalSources'] == [str(p.base/'Names.mpas'), str(selected)]
                    if command == 'mparm':
                        info = data['mparmInvocation']
                        source = info['resolvedInputs']['sources'][1]
                        assert source == {'path': str(selected), 'sha256': sha256(inputs[selected]).hexdigest()}
                        if replacement:
                            rule, = info['vendorUnits']
                            assert rule['source'] == source['path'] and rule['sha256'] == source['sha256']
                            assert rule['linkedCalls'] == ['STEPUNIT_$$_STEP$LONGWORD$$LONGWORD']
                    asm = (out/'Names.disasm.txt').read_text(encoding='ascii')
                    assert len(re.findall(r'\bbl\s+\w+\s+<STEPUNIT_\$\$_STEP\$', asm)) == 2
                    body = asm.split('<STEPUNIT_$$_STEP$LONGWORD$$LONGWORD>:\n', 1)[1].split('\n\n', 1)[0]
                    assert re.search(r'\badd\.w\s+r0, r0, r0, lsl #1\b', body), body
                    offset = 5 if replacement else 2
                    assert re.search(rf'\b(?:add\.w\s+r0, r0,|adds\s+r0,) #{offset}\b', body), body
                    image = (out/'Names.bin').read_bytes()
                    assert sha256(image).hexdigest() == data['sha256']
                    assert images.setdefault(replacement, (image, asm)) == (image, asm)
                    values, stats = arm_emulator.execute_target(out, 'Names', 2, 0x600D0113, get_target(target))
                    assert values == ([41, 62] if replacement else [38, 59]), values
                    print(target, profile, command, stats['cpuModel'], values, data['sha256'])
                    return data.get('mparmInvocation')

                accept(invoke(), False)
                if command == 'mparm':
                    previous = marker.read_bytes()
                    reject(invoke(operand=OTHER), 'MPARM001: Positional Pascal path')
                    assert any(file.read_bytes() == previous for file in out.glob('build-result.*.invalid'))
                    accept(invoke(operand=ORIGINAL.upper()), False)
                reject(invoke(excluded=OTHER, replace=EXTRA), 'PROJ001:')
                info = accept(invoke(excluded=ORIGINAL, replace=OTHER), True)
                if command == 'mparm':
                    replay = ['mparm', '--output', str(out), *info['driverArguments'], '--', *info['legacyArguments']]
                    assert accept(replay, True) == info
                assert all(path.read_bytes() == original for path, original in inputs.items())
            assert images[False][0] != images[True][0]


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
