"""Recheck explicit Pascal replacements against the currently selected exclusions."""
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
import compat.armbuild as armbuild

WORK = ROOT/'build/mparm-stage-1102'
MAIN = """program AliasProbe;
var Results: array[0..2] of DWord;
begin
  Results[0] := Adjust(Scale(9));
  Results[1] := Scale(Adjust(11));
  Results[2] := $600D0110;
  while True do;
end.
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    return path


def unit(path, name, expr):
    return write(path, f'unit {path.stem};\ninterface\nfunction {name}(X:DWord):DWord;\n'
                 f'implementation\nfunction {name}(X:DWord):DWord;\nbegin Result:=X{expr}; end;\nend.\n')


def alias(folder, source, name='Factors.mpas'):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/name
    path.hardlink_to(source)
    return path


class Probe:
    def __init__(self, base, *, missing=False, excluded='Factors.mpas'):
        self.base = base
        self.excluded = excluded
        self.first = base/'Appearing first'
        self.last = base/'Appearing last'
        self.legacy = base/'Legacy'/excluded
        self.project = write(base/'AliasProbe.mppar', '[DEVICE]\nName=STM32F401CC\nClock=84000000\n'
                             f'[FILES]\nFile0=AliasProbe.mpas\nFile1={excluded}\n'
                             '[SEARCH_PATH]\nPath0=Appearing first\nPath1=Legacy\nPath2=Appearing last\n')
        self.program = write(base/'AliasProbe.mpas', MAIN)
        if not missing:
            unit(self.legacy, 'Scale', '*2')
        self.scale = unit(base/'Owned/Factors.mpas', 'Scale', '*3')
        self.adjust = unit(base/'Owned/Bias.mpas', 'Adjust', '+5')

    def args(self, profile='debug', search=None):
        paths = ['-SP', str(search)] if search else []
        return ['--profile', profile, '--fpc-settings', '--exclude-unit', self.excluded,
                '--emcl-unit', f'Bias.emcl={self.adjust}', '--emcl-unit', f'Scale.emcl={self.scale}',
                '--', '-MSF', '-N', str(self.project), *paths, 'Scale.emcl', 'Bias.emcl',
                'AliasProbe.mpas', self.excluded]


def build(out, args, after_link=None):
    original = armbuild.build
    stdout, stderr = StringIO(), StringIO()

    def observe(*params, **kwargs):
        result = original(*params, **kwargs)
        if after_link:
            after_link()
        return result

    with (patch.object(armbuild, 'build', observe), redirect_stdout(stdout), redirect_stderr(stderr)):
        status = apc.main(['mparm', '--output', str(out), *args])
    return status, stdout.getvalue(), stderr.getvalue()


class ExclusionAliasTests(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.out = self.base/'out'

    def reject(self, probe, folder, *, preexisting=False, search=None):
        target = folder/probe.excluded
        before = probe.scale.read_bytes()
        if preexisting:
            alias(folder, probe.scale, probe.excluded)
        read = apc._read_input

        def observe(path, records):
            result = read(path, records)
            if path == probe.scale:
                alias(folder, path, probe.excluded)
            return result

        with (patch.object(apc, '_read_input', observe),
              patch.object(apc, 'translate', side_effect=AssertionError('reached translation'))):
            status, stdout, stderr = build(self.out, probe.args(search=search))
        self.assertEqual(status, 1, stderr)
        code = 'MPARM001' if preexisting else 'MPARM006'
        self.assertIn(f'{code}: Replacement for Scale.emcl ({probe.scale}) reintroduces '
                      f'excluded unit {probe.excluded} resolved to {target}', stderr)
        self.assertTrue(target.samefile(probe.scale))
        self.assertEqual(target.read_bytes(), before)
        self.assertNotIn('BUILD OK', stdout)
        self.assertFalse((self.out/'build-result.json').exists())
        self.assertFalse((self.out/'generated').exists())

    def test_preexisting_alias_keeps_initial_diagnostic(self):
        p = Probe(self.base/'src')
        self.reject(p, p.first, preexisting=True)

    def test_newly_selected_exclusion_in_manifest_search_path(self):
        p = Probe(self.base/'src')
        self.reject(p, p.first)

    def test_exclusion_did_not_exist_initially(self):
        p = Probe(self.base/'src', missing=True)
        self.reject(p, p.first)

    def test_exclusion_at_project_root(self):
        p = Probe(self.base/'src')
        self.reject(p, p.base)

    def test_cli_path_precedes_project_search(self):
        p = Probe(self.base/'src')
        search = self.base/'command line'
        search.mkdir()
        self.reject(p, search, search=search)

    def test_different_name_same_physical_file(self):
        p = Probe(self.base/'src', excluded='Omitted.mpas')
        self.reject(p, p.first)

    def test_existing_excluded_path_gets_same_bytes_but_new_identity(self):
        from compat.mparm import ProjectSelection
        from compat.project import build_inputs, resolved_exclusions
        p = Probe(self.base/'src', missing=True)
        p.legacy.parent.mkdir()
        p.legacy.write_bytes(p.scale.read_bytes())
        _, flags, _, project = build_inputs(p.project, [p.excluded])
        selection = ProjectSelection((), tuple(flags))
        rules = [dict(library='Scale.emcl', source=str(p.scale))]
        selection.verify(project, replacements=rules)
        before = resolved_exclusions(project)
        self.assertFalse(p.legacy.samefile(p.scale))
        backup = p.legacy.with_suffix('.separate')
        p.legacy.rename(backup)
        p.legacy.hardlink_to(p.scale)
        self.assertEqual(p.legacy.read_bytes(), backup.read_bytes())
        self.assertEqual(resolved_exclusions(project), before)
        with self.assertRaisesRegex(ValueError, 'MPARM006: Replacement for Scale.emcl') as raised:
            selection.verify(project, replacements=rules)
        self.assertIn(str(p.scale), str(raised.exception))
        self.assertIn(str(p.legacy), str(raised.exception))

    def test_identical_contents_independent_files_and_unselected_alias(self):
        from compat.mparm import ProjectSelection
        from compat.project import build_inputs
        p = Probe(self.base/'src')
        _, flags, _, project = build_inputs(p.project, [p.excluded])
        selection = ProjectSelection((), tuple(flags))
        rules = [dict(library='Scale.emcl', source=str(p.scale))]
        hidden = alias(p.last, p.scale)
        self.assertTrue(hidden.samefile(p.scale))
        selection.verify(project, replacements=rules)
        p.first.mkdir()
        copy = p.first/p.excluded
        copy.write_bytes(p.scale.read_bytes())
        self.assertFalse(copy.samefile(p.scale))
        selection.verify(project, replacements=rules)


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
        reference = None
        for mode in ('unchanged', 'copy', 'different', 'lower', 'cli-first', 'manifest', 'root', 'cli'):
            base = run/profile/mode
            p = Probe(base/'src')
            out = base/'out'
            search = p.legacy.parent if mode == 'cli-first' else None
            if mode == 'cli':
                search = base/'cli'
                search.mkdir()
            destination = {'lower': p.last, 'root': p.base, 'cli': search}.get(mode, p.first)
            conflict = destination/p.excluded
            original = {f: f.read_bytes() for f in (p.program, p.project, p.legacy, p.adjust, p.scale)}

            def change():
                if mode == 'copy':
                    destination.mkdir()
                    conflict.write_bytes(original[p.scale])
                elif mode == 'different':
                    unit(conflict, 'Scale', '*8')
                elif mode != 'unchanged':
                    alias(destination, p.scale)

            args = p.args(profile, search)
            status, stdout, stderr = build(out, args, change)
            marker = out/'build-result.json'
            assert all(path.read_bytes() == old for path, old in original.items())
            if mode in ('manifest', 'root', 'cli'):
                assert status == 1 and 'MPARM006: Replacement for Scale.emcl' in stderr, stderr
                assert str(p.scale) in stderr and str(conflict) in stderr and conflict.samefile(p.scale)
                assert 'BUILD OK' not in stdout and not marker.exists()
                for suffix in ('bin', 'hex', 'elf'):
                    assert not (out/f'AliasProbe.{suffix}').exists()
                    assert len(list(out.glob(f'AliasProbe.{suffix}.*.invalid'))) == 1
                repeat = base/'repeat'
                rc, sout, serr = build(repeat, args)
                assert rc == 1 and 'MPARM001: Replacement for Scale.emcl' in serr, serr
                assert 'BUILD OK' not in sout and not (repeat/'generated').exists()
                print(profile, mode, 'MPARM006 after linking, MPARM001 on repeat')
                continue
            assert status == 0, (stdout, stderr)
            if mode != 'unchanged':
                assert conflict.samefile(p.scale) == (mode in ('lower', 'cli-first'))
            data = json.loads(marker.read_bytes())
            assert data['profile'] == profile and data['compilerSha256'] == data['rtlCompilerSha256']
            project = data['legacyProject']
            assert project['excludedUnits'] == [p.excluded]
            assert project['sources'] == [str(p.program)]
            assert project['additionalSources'] == [str(p.adjust), str(p.scale)]
            info = data['mparmInvocation']
            asm = (out/'AliasProbe.disasm.txt').read_text(encoding='ascii')
            expected = [('Bias.emcl', p.adjust, 'ADJUST'), ('Scale.emcl', p.scale, 'SCALE')]
            for row, (library, source, name) in zip(info['vendorUnits'], expected, strict=True):
                assert row['library'] == library and row['source'] == str(source)
                assert row['sha256'] == sha256(original[source]).hexdigest()
                target, = row['linkedCalls']
                assert target.startswith(source.stem.upper()+'_$$_'+name+'$')
                assert len(re.findall(r'\bbl\s+\w+\s+<' + re.escape(target) + '>', asm)) == 2
            binary = (out/'AliasProbe.bin').read_bytes()
            assert sha256(binary).hexdigest() == data['sha256']
            if reference is None:
                reference = (binary, asm)
            assert reference == (binary, asm)
            values, stats = arm_emulator.execute_target(out, 'AliasProbe', 2, 0x600D0110, get_target('STM32F401CC'))
            assert values == [32, 48], values
            print(profile, mode, stats['cpuModel'], values, data['sha256'])


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        check_linked()
    else:
        unittest.main()
