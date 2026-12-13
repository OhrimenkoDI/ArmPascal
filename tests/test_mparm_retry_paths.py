"""Equivalent --output spellings must retire the same mPARM result after a rejected retry."""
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
import test_external_contracts as sample
import test_mparm_stale as stale

WORK = ROOT/'build/mparm-retry-paths'


def alias(out):
    return out.parent/'..'/out.parent.name/out.name


class RetryPathTests(unittest.TestCase):
    def setUp(self):
        fixture = stale.MparmStaleTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.previous()
        self.f = fixture

    def test_retire_through_parent_segment(self):
        f = self.f
        before = f.snapshot()
        old = before.pop(f.marker.name)
        f.out = alias(f.out)
        f.reject('-N', str(f.project), '-fo16')
        retired, = f.out.glob('build-result.*.invalid')
        self.assertEqual(retired.read_bytes(), old)
        after = f.snapshot()
        after.pop(retired.name)
        self.assertEqual(before, after)

    def test_foreign_or_busy_directory(self):
        f = self.f
        before = f.snapshot()
        f.out = alias(f.out)
        f.reject('-N', 'Another.mppar', '-fo16')
        with apc.backend().project_lock(f.out.resolve()):
            f.reject('-N', str(f.project), '-fo16')
        self.assertEqual(before, f.snapshot())

    def test_mismatch_with_physical_path(self):
        f = self.f
        other = f.base/'another'
        with patch.object(Path, 'resolve', return_value=other):
            self.assertIsNone(apc._mparm_result_stamp(alias(f.out)))

    def test_parent_segment_cannot_escape_build(self):
        f = self.f
        with patch.object(apc, 'ROOT', f.base):
            self.assertIsNone(apc._mparm_result_stamp(f.base/'build'/'..'/f.out.name))


def linked():
    from arm_emulator import execute_target
    from compat.targets import get_target
    if not __debug__:
        raise RuntimeError('Assertions required')
    WORK.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix='retry-', dir=WORK))
    rows = []
    for cpu in ('STM32F401CC', 'STM32F401RC'):
        project, old, own = sample.prepare(root/cpu, cpu, sample.PROVIDER)
        first = sample.write(project.parent/'first dir'/old.name, sample.DECL)
        second = sample.write(project.parent/'second dir'/old.name, sample.DECL)
        old.unlink()
        for profile in ('debug', 'release'):
            out, args = sample.command(project, profile, own)
            args.insert(1, '--external-contract=Arithmetic.emcl=Storage.mpas')
            args[args.index('--output')+1] = str(alias(out))
            args[-1:] = ['-SP', str(first.parent), '-SP', str(second.parent), str(first)]
            marker = out/'build-result.json'
            for step in ('initial', 'retry'):
                assert 'MPARM005' in sample.build(args, 0)
                data = json.loads(marker.read_bytes())
                image = (out/'CheckBindings.bin').read_bytes()
                assert data['target'] == cpu and data['profile'] == profile
                assert data['sha256'] == sha256(image).hexdigest()
                contract = data['mparmInvocation']['vendorUnits'][0]['externalContract']
                assert Path(contract['path']) == first
                listing = (out/'CheckBindings.disasm.txt').read_text('ascii')
                for label in (r'UPDATE\$WORD\$\$LONGWORD', 'CLEAR'):
                    assert len(re.findall(r'\bbl\s+\w+ <STORAGE_\$\$_'+label+'>', listing)) == 1
                values, stats = execute_target(out, 'CheckBindings', 4, 0x600D1340, get_target(cpu))
                assert values == [4, 0x80020007, 0x8001FF05, 0] and not stats['mmio']
                rows.append(dict(cpu=cpu, profile=profile, step=step, sha256=data['sha256'],
                                 flash=len(image), ram=data['staticRamBytes'], values=values))
                print(rows[-1], flush=True)
                if step == 'initial':
                    reference = image
                    before = marker.read_bytes()
                    error = sample.build([*args[:-1], str(second)], 1)
                    assert 'MPARM001:' in error and str(second) in error, error
                    assert not marker.exists()
                    retired, = out.glob('build-result.*.invalid')
                    assert retired.read_bytes() == before
                else:
                    assert image == reference
    (root/'verified.json').write_text(json.dumps(rows, indent=2)+'\n', encoding='utf-8')
    print(root)


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
