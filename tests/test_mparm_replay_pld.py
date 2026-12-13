"""Replay must not import both the old and new copies of a project definitions file."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
import apc
import test_mparm_declared_pld as sample
import test_external_contracts as helper

WORK = ROOT/'build/mparm-replay-pld'
OPT = '--expect-project-pld='


class ProjectPldReplay(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        driver, legacy = sample.fixture(self.base)
        self.pld = self.base/'Project defs/Build.pld'
        self.higher = self.base/'Defs/Build.pld'
        self.command = ['mparm', '--output', str(self.base/'out')]
        self.raw = [*self.command, *driver, '--', *legacy]

    def record(self, args):
        with patch.object(apc, 'build') as link:
            helper.build(args, 0)
            info = link.call_args.kwargs['mparm']
        return [*self.command, *info['driverArguments'], '--', *info['legacyArguments']]

    def reject(self, args):
        with patch.object(apc, 'build') as link:
            error = helper.build(args, 1)
            link.assert_not_called()
        self.assertIn('MPARM001:', error)
        self.assertIn('--expect-project-pld', error)
        return error

    def test_pinned_absolute_project_operand_cannot_become_additive(self):
        replay = self.record([*self.raw, './Build.pld'])
        self.assertEqual(replay.count(OPT+'0='+str(self.pld)), 1)
        self.assertEqual(self.record(replay), replay)
        sample.write(self.higher, self.pld.read_text())
        error = self.reject(replay)
        self.assertIn(str(self.pld), error)
        self.assertIn(str(self.higher), error)
        self.assertIn(OPT+'0='+str(self.higher), self.record(self.raw))

    def test_changed_search_order(self):
        first = sample.write(self.higher, 'FirstFlag\n')
        second = sample.write(self.base/'Common/Build.pld', 'SecondFlag\n')
        replay = self.record(self.raw)
        a, b = [replay.index(str(file.parent)) for file in (first, second)]
        replay[a], replay[b] = replay[b], replay[a]
        self.assertIn(str(second), self.reject(replay))

    def test_reject_duplicate_and_unmatched_assertions(self):
        replay = self.record(self.raw)
        for value in ('0='+str(self.pld), '1='+str(self.pld), '0=Build.pld', 'invalid', ''):
            with self.subTest(value=value):
                self.reject([replay[0], OPT+value, *replay[1:]])

    def test_several_bindings_remain_distinct(self):
        project = self.base/'FlagProbe.mppar'
        second = sample.write(self.base/'Other.pld', 'SecondFlag\n')
        sample.write(project, project.read_text().replace('File0=Build.pld', 'File0=Build.pld\nFile1=Other.pld'))
        replay = self.record([*self.raw, 'Other.pld'])
        self.assertIn(OPT+'1='+str(second), replay)
        self.assertEqual(self.record(replay), replay)
        self.reject([arg for arg in replay if arg != str(second)])
        self.reject([arg for arg in replay if arg != OPT+'1='+str(second)])
        self.reject([arg for arg in replay if arg not in (str(second), str(self.pld))])

    def test_changed_manifest_index(self):
        replay = self.record(self.raw)
        project = self.base/'FlagProbe.mppar'
        sample.write(self.base/'Other.pld', 'OtherFlag\n')
        sample.write(project, project.read_text().replace('File0=Build.pld', 'File0=Other.pld\nFile1=Build.pld'))
        self.assertIn('1='+str(self.pld), self.reject(replay))
        self.assertIn(OPT+'1='+str(self.pld), self.record(self.raw))

    def test_independent_explicit_definitions_remain_additive(self):
        other = self.base/'Alternative/Build.pld'
        raw = [str(other) if arg == 'Build.pld' else arg for arg in self.raw]
        replay = self.record(raw)
        self.assertFalse(any(arg.startswith(OPT) for arg in replay))
        self.assertEqual(self.record(replay), replay)


def linked():
    from arm_emulator import execute_target
    from compat.targets import get_target
    from emulator_version import engine_info
    engine_info()
    if not __debug__:
        raise RuntimeError('Assertions required')
    WORK.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix='matrix-', dir=WORK))
    rows = []
    for cpu in ('STM32F401CC', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            base = root/cpu/profile
            driver, legacy = sample.fixture(base)
            project = base/'FlagProbe.mppar'
            sample.write(project, project.read_text().replace('STM32F401CC', cpu))
            sample.write(base/'FlagProbe.mpas', sample.MAIN.replace('Results[2] := 101;',
                         '{$IFDEF DifferentValue}\n  Results[2] := 303;\n  {$ELSE}\n  Results[2] := 101;\n  {$ENDIF}'))
            # Start with relative -N and -SP, then repeat from a directory containing decoys.
            legacy = ['-p'+cpu if arg.startswith('-p') else '-N'+project.name if arg.startswith('-N')
                      else '-SP'+Path(arg[3:]).name if arg.startswith('-SP') else arg for arg in legacy]
            fresh = [*driver, '--profile', profile, '--', *legacy]
            original = base/'Project defs/Build.pld'
            higher = base/'Defs/Build.pld'
            sample.write(root/'Defs/Build.pld', 'DifferentValue\n')
            sample.unit(root/'Defs/Adjust.mpas', 'PlusTwo', '+11')
            out = base/'result'
            marker = out/'build-result.json'
            for step in ('initial', 'replay', 'conflict', 'fresh'):
                if step == 'conflict':
                    sample.write(higher, 'DifferentValue\n')
                    sample.unit(higher.parent/'Adjust.mpas', 'PlusTwo', '+7')
                    saved = marker.read_bytes()
                if step in ('initial', 'fresh'):
                    result = sample.run(out, fresh, base)
                else:
                    result = sample.run(out, replay, root)
                if step == 'conflict':
                    assert result.returncode == 1 and 'MPARM001:' in result.stderr, result.stderr
                    assert '--expect-project-pld' in result.stderr and not marker.exists()
                    retired, = out.glob('build-result.*.invalid')
                    assert retired.read_bytes() == saved
                    continue
                assert result.returncode == 0, result.stderr
                data = json.loads(marker.read_bytes())
                info = data['mparmInvocation']
                flags, = info['resolvedInputs']['definesFiles']
                assert Path(flags['path']) == (higher if step == 'fresh' else original)
                assert data['target'] == cpu and data['profile'] == profile
                image = (out/'FlagProbe.bin').read_bytes()
                assert sha256(image).hexdigest() == data['sha256']
                if step == 'initial':
                    replay = [*info['driverArguments'], '--', *info['legacyArguments']]
                    reference = (image, info['argumentsSha256'])
                elif step == 'replay':
                    assert reference == (image, info['argumentsSha256'])
                else:
                    assert image != reference[0] and info['argumentsSha256'] != reference[1]
                asm = (out/'FlagProbe.disasm.txt').read_text('ascii')
                for symbol in ('OWNMATH_$$_TRIPLE', 'ADJUST_$$_PLUSTWO'):
                    assert len(re.findall(r'\bbl\s+\w+\s+<' + re.escape(symbol), asm)) == 1
                values, stats = execute_target(out, 'FlagProbe', 3, 0x600D0105, get_target(cpu))
                assert values == ([42, 22, 202] if step == 'fresh' else [42, 17, 101]) and not stats['mmio']
                rows.append(dict(cpu=cpu, profile=profile, step=step, sha256=data['sha256'],
                                 flash=len(image), ram=data['staticRamBytes'], values=values))
            print(cpu, profile, len(rows), flush=True)
    (root/'verified.json').write_text(json.dumps(rows, indent=2)+'\n', encoding='utf-8')
    print(root)


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
