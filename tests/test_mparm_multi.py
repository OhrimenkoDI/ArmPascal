"""Verify simultaneous mPARM replacements, search paths and retained project sources."""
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

WORK = ROOT / 'build/mparm-multi'
PROJECT = ('[DEVICE]\nName=STM32F401CC\nClock=84000000\n'
           '[FILES]\nFile0=Multi.mpas\nFile1=Adjust.mpas\n')
PROGRAM = """program Multi;
uses Adjust, AdjustExtra;
var Results: array[0..3] of DWord;
begin
  Results[0] := PlusTwo(ScaleValue(4));
  Results[1] := ScaleValue(PlusTwo(7));
  Results[2] := ScaleValue(0);
  Results[3] := $600D0092;
  while True do;
end.
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    return path


def unit(path, function, expression):
    return write(path, f'unit {path.stem};\ninterface\nfunction {function}(X:DWord):DWord;\n'
                       f'implementation\nfunction {function}(X:DWord):DWord;\n'
                       f'begin Result:=X{expression}; end;\nend.\n')


class Probe:
    def __init__(self, base):
        self.base = base
        self.project = write(base / 'Multi.mppar', PROJECT)
        self.program = write(base / 'Multi.mpas', PROGRAM)
        self.listed = unit(base / 'search path/Adjust.mpas', 'ScaleValue', '*3')
        self.own = unit(base / 'owned/Adjust.mpas', 'ScaleValue', '*5')
        self.extra = unit(base / 'owned/AdjustExtra.mpas', 'PlusTwo', '+2')

    def args(self, output, first, *, profile='debug', exclude=False, project_search=False, reverse=False):
        rules = [f'Scale.emcl={first}', f'Add.emcl={self.extra}']
        if reverse:
            rules.reverse()
        options = [item for rule in rules for item in ('--emcl-unit', rule)]
        if exclude:
            options.extend(['--exclude-unit', 'Adjust.mpas'])
        search = [] if project_search else ['-SP', str(self.listed.parent)]
        return ['mparm', '--output', str(output), '--profile', profile, '--fpc-settings',
                *options, '--', '-MSF', '-N', str(self.project), *search,
                'ADD.EMCL', 'scale.emcl', 'Multi.mpas', 'Adjust.mpas']


class MultiTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.probe = Probe(Path(tmp.name))
        self.output = self.probe.base / 'out'

    def reject(self, first, *fragments, **opts):
        p = self.probe
        stderr = StringIO()
        before = {path: path.read_bytes() for path in p.base.rglob('*') if path.is_file()}
        with (redirect_stderr(stderr), redirect_stdout(StringIO()),
              patch.object(apc, 'build_locked', side_effect=AssertionError('reached compiler'))):
            status = apc.main(p.args(self.output, first, **opts))
        self.assertEqual(status, 1)
        error = stderr.getvalue().splitlines()[-1]
        for fragment in ('MPARM001:', 'scale.emcl', *fragments):
            self.assertIn(str(fragment), error)
        self.assertFalse((self.output / 'build-result.json').exists())
        self.assertEqual(before, {path: path.read_bytes() for path in before})

    def test_excluded_source_cannot_return_via_cli_search(self):
        self.reject(self.probe.listed, 'excluded', self.probe.listed, exclude=True, reverse=True)

    def test_excluded_source_cannot_return_via_project_search(self):
        p = self.probe
        write(p.project, PROJECT + '[SEARCH_PATH]\nPath0=search path\n')
        self.reject(p.listed, 'excluded', p.listed, exclude=True, project_search=True)

    def test_hardlink_cannot_reintroduce_an_excluded_file(self):
        p = self.probe
        alias = p.base / 'alternate/Adjust.mpas'
        alias.parent.mkdir()
        alias.hardlink_to(p.listed)
        self.reject(alias, 'excluded', p.listed, alias, exclude=True)

    def test_cli_search_precedes_project_search(self):
        p = self.probe
        write(p.project, PROJECT + '[SEARCH_PATH]\nPath0=owned\n')
        self.reject(p.listed, 'excluded', p.listed, exclude=True)

    def test_duplicate_mapping_reports_both_libraries_and_paths(self):
        p = self.probe
        p.extra = p.listed
        self.reject(p.own, 'Duplicate Pascal replacement', 'add.emcl', p.listed, p.own)

    def test_retained_name_conflict_identifies_both_paths(self):
        p = self.probe
        self.reject(p.own, 'conflicts', p.own, p.listed, reverse=True)

    def test_project_root_wins_over_search_path(self):
        p = self.probe
        local = unit(p.base / 'Adjust.mpas', 'ScaleValue', '*7')
        self.reject(p.listed, 'conflicts', local, p.listed)

    def test_main_program_is_not_a_replacement_unit(self):
        self.reject(self.probe.program, 'main program', self.probe.program)


def check_linked():
    import arm_emulator
    from compat.targets import get_target
    from emulator_version import engine_info
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine_info()
    for profile in ('debug', 'release'):
        for mode in ('listed', 'replacement', 'unused', 'readded', 'conflict'):
            probe = Probe(WORK / 'inputs' / mode)
            replacement = mode == 'replacement'
            if mode == 'unused':
                write(probe.program, PROGRAM.replace('PlusTwo', ''))
            first = probe.own if replacement or mode == 'conflict' else probe.listed
            out = WORK / profile / mode
            args = probe.args(out, first, profile=profile, exclude=replacement or mode == 'readded',
                              reverse=profile == 'release')
            hashes = {path: sha256(path.read_bytes()).digest()
                      for path in probe.base.rglob('*') if path.is_file()}
            run = subprocess.run([sys.executable, '-B', str(ROOT/'apc.py'), *args],
                                 cwd=ROOT, capture_output=True, timeout=90)
            marker = out / 'build-result.json'
            assert all(sha256(path.read_bytes()).digest() == digest for path, digest in hashes.items())
            assert run.stderr.count(b'MPARM005:') == 2, run.stderr
            if mode in ('readded', 'conflict'):
                reason = b'excluded' if mode == 'readded' else b'conflicts'
                error = run.stderr.splitlines()[-1]
                assert run.returncode == 1 and reason in error and b'scale.emcl' in error, error
                assert not marker.exists() and not (out / 'generated').exists()
                print(profile, mode, 'rejected before translation')
                continue
            if mode == 'unused':
                assert run.returncode == 1 and b'No direct program call' in run.stderr, run.stderr
                assert b'AdjustExtra.mpas' in run.stderr.splitlines()[-1] and b'BUILD OK' not in run.stdout
                assert b'ADD.EMCL' in run.stderr.splitlines()[-1]
                assert not marker.exists() and not (out / 'Multi.bin').exists()
                print(profile, mode, 'rejected')
                continue
            assert run.returncode == 0, (run.stderr, run.stdout)
            result = json.loads(marker.read_bytes())
            assert result['status'] == 'passed' and result['profile'] == profile
            assert result['legacyProject']['excludedUnits'] == (['Adjust.mpas'] if replacement else [])
            sources = result['legacyProject']['sources'] + result['legacyProject']['additionalSources']
            assert len(sources) == 3 and set(sources) == {str(probe.program), str(first), str(probe.extra)}
            listing = (out / 'Multi.disasm.txt').read_text(encoding='ascii')
            mappings = {row['library']: row for row in result['mparmInvocation']['vendorUnits']}
            for lib, path, routine in [('scale.emcl', first, 'SCALEVALUE'), ('ADD.EMCL', probe.extra, 'PLUSTWO')]:
                mapping = mappings[lib]
                assert mapping['source'] == str(path) and mapping['sha256'] == sha256(path.read_bytes()).hexdigest()
                target, = mapping['linkedCalls']
                assert target.startswith(path.stem.upper() + '_$$_' + routine)
                calls = re.findall(r'\bbl\s+\w+\s+<' + re.escape(target) + '>', listing)
                assert len(calls) == (3 if routine == 'SCALEVALUE' else 2)
            values, stats = arm_emulator.execute_target(out, 'Multi', 3, 0x600D0092, get_target('STM32F401CC'))
            factor = 5 if replacement else 3
            assert values == [4 * factor + 2, (7 + 2) * factor, 0], values
            assert result['sha256'] == sha256((out / 'Multi.bin').read_bytes()).hexdigest()
            print(profile, mode, values, stats['cpuModel'], result['sha256'])


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
