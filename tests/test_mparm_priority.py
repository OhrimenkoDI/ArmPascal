"""Recheck selected project sources and PLDs before publishing a full mPARM command."""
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

WORK = ROOT/'build/mparm-stage-1030'
NAMES = ['Priority.mpas', 'Choice.mpas', *(f'Part{i}.mpas' for i in range(1, 6))]
LIBS = [f'__Lib_{name}.emcl' for name in (
    'Math', 'MathDouble', 'Delays', 'System_4XX', 'GPIO_32F401x_Defs', 'GPIO_32F4x1',
    'String', 'Conversions', 'Trigon', 'Button', 'I2C_32F4x1_123', 'UART_126')]
MAIN = """program Priority;
var Results: array[0..3] of DWord;
begin
  Results[0] := Adjust(11);
  Results[1] := Triple(14);
  {$IFDEF FirstFlag}
  Results[2] := 101;
  {$ELSE}
  Results[2] := 202;
  {$ENDIF}
  Results[3] := $600D0103;
  while True do;
end.
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    return path


def unit(path, name, expr):
    write(path, f'unit {path.stem};\ninterface\nfunction {name}(x:DWord):DWord;\n'
          f'implementation\nfunction {name}(x:DWord):DWord;\nbegin Result:=x{expr}; end;\nend.\n')


def fixture(base, profile='debug', configured=False):
    dirs = [base/name for name in ('First', 'Active source', 'Last', 'Owned')]
    _, active, _, own = dirs
    for directory in dirs:
        directory.mkdir(parents=True, exist_ok=True)
    project = write(base/'Priority.mppar', '[DEVICE]\nName=STM32F401CC\nClock=84000000\n[FILES]\n' +
                    ''.join(f'File{i}={name}\n' for i, name in enumerate(NAMES)) +
                    '[PLDS]\nFile0=Profile.pld\n' +
                    ('[SEARCH_PATH]\nPath0=Appearing\nPath1=Active source\n' if configured else ''))
    write(base/NAMES[0], MAIN)
    for name in NAMES[2:]:
        write(active/name, f'unit {Path(name).stem};\ninterface\nimplementation\nend.\n')
    unit(active/'Choice.mpas', 'Adjust', '+5')
    write(active/'Profile.pld', 'FirstFlag\n')
    unit(own/'OwnMath.mpas', 'Triple', '*3')
    profile_args = ['--profile', profile] if profile == 'release' else []
    search = [] if configured else [f'-SP{path}' for path in dirs]
    return [*profile_args, '--fpc-settings', '--emcl-unit', f"Neutral.emcl={own/'OwnMath.mpas'}",
            '--', '-MSF', '-DBG', '-pSTM32F401CC', '-UICD', '-LHF', '-BIN', '-Y', '-DL', '-SSA',
            '-RA', '-O11111114', '-fo84', '-N'+str(project), *search, *LIBS, 'Neutral.emcl', *NAMES]


def invoke(out, args, after_link=None):
    stdout, stderr = StringIO(), StringIO()
    original = armbuild.build

    def observe(*params, **kwargs):
        result = original(*params, **kwargs)
        if after_link:
            after_link()
        return result

    with (patch.object(armbuild, 'build', observe), redirect_stdout(stdout), redirect_stderr(stderr)):
        status = apc.main(['mparm', '--output', str(out), *args])
    return status, stdout.getvalue(), stderr.getvalue()


def add_file(directory, name):
    if name == 'Choice.mpas':
        unit(directory/name, 'Adjust', '+20')
    else:
        write(directory/name, 'OtherFlag\n')


def replay(data):
    info = data['mparmInvocation']
    args = [*info['driverArguments'], '--', *info['legacyArguments']]
    assert sha256(json.dumps(args, separators=(',', ':')).encode('ascii')).hexdigest() == info['argumentsSha256']
    return args


class PriorityTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.out = self.base/'out'

    def reject_early(self, name, directory, *, configured=False, duplicate=False, identical=False):
        args = fixture(self.base, configured=configured)
        if duplicate:
            args.append('Profile.pld')
        prior = self.base/'Active source'/name
        content = prior.read_bytes()
        new = self.base/directory/name
        read = apc._read_input

        def observe(path, records):
            result = read(path, records)
            if path == prior:
                if identical:
                    new.write_bytes(content)
                else:
                    add_file(new.parent, name)
            return result

        with (patch.object(apc, '_read_input', observe),
              patch.object(apc, 'translate', side_effect=AssertionError('reached translation'))):
            status, stdout, stderr = invoke(self.out, args)
        self.assertEqual(status, 1, stderr)
        self.assertIn('MPARM006: Project', stderr)
        self.assertIn(f'selection changed: {prior} -> {new}', stderr)
        self.assertEqual(prior.read_bytes(), content)
        self.assertTrue(new.is_file())
        self.assertNotIn('BUILD OK', stdout)
        self.assertFalse((self.out/'build-result.json').exists())
        self.assertFalse((self.out/'generated').exists())

    def test_new_source_in_project_root(self):
        self.reject_early('Choice.mpas', '')

    def test_new_source_under_first_cli_path(self):
        self.reject_early('Choice.mpas', 'First')

    def test_identical_source_still_changes_origin(self):
        self.reject_early('Choice.mpas', 'First', identical=True)

    def test_new_pld_even_when_also_passed_on_command_line(self):
        self.reject_early('Profile.pld', 'First', duplicate=True)

    def test_newly_created_manifest_search_path(self):
        self.reject_early('Profile.pld', 'Appearing', configured=True)

    def test_excluded_unit_and_lower_priority_alternatives_do_not_matter(self):
        from compat.mparm import ProjectSelection
        fixture(self.base)
        dirs = (self.base/'First', self.base/'Active source', self.base/'Last')
        _, flags, _, project = apc.build_inputs(self.base/'Priority.mppar', ['Part5.mpas'], dirs)
        check = ProjectSelection(dirs, tuple(flags))
        write(self.base/'Part5.mpas', 'excluded\n')
        add_file(self.base/'Last', 'Profile.pld')
        add_file(self.base/'Last', 'Choice.mpas')
        check.verify(project)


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
        for name, expected in [('lower', [16, 42, 101]), ('Choice.mpas', [31, 42, 101]),
                               ('Profile.pld', [16, 42, 202])]:
            base = run/profile/name
            src = base/'src'
            args = fixture(src, profile)
            active = src/'Active source'

            def late_edit():
                if name == 'lower':
                    add_file(src/'Last', 'Choice.mpas')
                    add_file(src/'Last', 'Profile.pld')
                else:
                    add_file(src/'First', name)

            if name != 'lower':
                out = base/'rejected'
                before = (active/name).read_bytes()
                status, stdout, stderr = invoke(out, args, late_edit)
                assert status == 1 and 'MPARM006: Project' in stderr, stderr
                assert str(active/name) in stderr and str(src/'First'/name) in stderr
                assert (active/name).read_bytes() == before
                assert 'BUILD OK' not in stdout and not (out/'build-result.json').exists()
                for suffix in ('bin', 'hex', 'elf'):
                    assert not (out/f'Priority.{suffix}').exists()
                    assert len(list(out.glob(f'Priority.{suffix}.*.invalid'))) == 1
                print(profile, name, 'MPARM006 after linking')

            evidence = []
            for mode in ('accepted', 'replay'):
                out = base/mode
                if mode == 'accepted':
                    status, stdout, stderr = invoke(out, args, late_edit if name == 'lower' else None)
                else:
                    # Replay only the recorded arguments, in a fresh process with a different cwd.
                    proc = subprocess.run([sys.executable, '-B', str(ROOT/'apc.py'), 'mparm',
                                           '--output', str(out), *args], cwd=run, timeout=90,
                                          text=True, errors='replace', capture_output=True)
                    status, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
                assert status == 0, (stdout, stderr)
                assert all(code in stderr for code in ('MPARM002:', 'MPARM003:', 'MPARM005:'))
                data = json.loads((out/'build-result.json').read_bytes())
                info = data['mparmInvocation']
                args = replay(data)
                assert info['effectiveProfile'] == data['profile'] == profile
                assert info['legacyArguments'].count('-SP') == 4 and info['positionalSources'] == NAMES
                assert info['vendorLibrariesReplaced'] == LIBS
                assert data['compilerSha256'] == data['rtlCompilerSha256']
                selected = info['resolvedInputs']
                for file, record in [('Choice.mpas', selected['sources'][1]),
                                     ('Profile.pld', selected['definesFiles'][0])]:
                    path = (src/'First' if file == name else active)/file
                    assert record == {'path': str(path), 'sha256': sha256(path.read_bytes()).hexdigest()}
                own, = info['vendorUnits']
                assert own['source'] == str(src/'Owned/OwnMath.mpas')
                asm = (out/'Priority.disasm.txt').read_text(encoding='ascii')
                for symbol in ('CHOICE_$$_ADJUST', 'OWNMATH_$$_TRIPLE'):
                    assert len(re.findall(r'\bbl\s+\w+\s+<' + re.escape(symbol), asm)) == 1
                assert own['linkedCalls'][0].startswith('OWNMATH_$$_TRIPLE')
                binary = (out/'Priority.bin').read_bytes()
                assert sha256(binary).hexdigest() == data['sha256']
                values, stats = arm_emulator.execute_target(out, 'Priority', 3, 0x600D0103, get_target('STM32F401CC'))
                assert values == expected, values
                evidence.append((info, asm, binary))
                print(profile, name, mode, stats['cpuModel'], values, data['sha256'])
            assert evidence[0] == evidence[1]


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
