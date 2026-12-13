"""Additional mparm units keep the original manifest and legacy arguments intact."""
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
import compat.armbuild as armbuild
import test_external_contracts as sample

WORK = ROOT/'build/cli-1411'
PROVIDER = sample.PROVIDER.replace('unit Storage;', 'unit Storage;\nuses Factor;').replace(
    'Shared:=Shared+Value;', 'Shared:=Shared+Adjust(Value);')
FACTOR = """unit Factor;
uses Delta;
function Adjust(X: Word): DWord;
implementation
function Adjust(X: Word): DWord;
begin Result := X + Amount; end;
end.
"""
DELTA = """unit Delta;
function Amount: Word;
implementation
function Amount: Word;
begin Result := 3; end;
end.
"""


class Probe:
    def __init__(self, base, target='STM32F401CC'):
        project, old, own = sample.prepare(base, target, PROVIDER)
        self.project, self.old, self.own = project, old, own
        self.delta = sample.write(base/'More inputs/Delta.pas', DELTA)
        self.factor = sample.write(base/'More inputs/Factor.mpas', FACTOR)
        self.raw = project.read_bytes()

    def command(self, *units, profile='debug'):
        out, args = sample.command(self.project, profile, self.own)
        args[1:1] = ['--unit='+str(path) for path in units]
        return out, args


class AdditionalUnits(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.p = Probe(Path(tmp.name))

    def test_selectors(self):
        p = self.p
        base = p.project.parent
        for path in (p.factor, p.old, p.own, base/'CheckBindings.mpas', base/'Missing.pas',
                     sample.write(base/'Other.inc', DELTA), sample.write(base/'Other/Factor.pas', FACTOR),
                     sample.write(base/'owned/debug/Transient.mpas', FACTOR)):
            with self.subTest(path=path):
                out, args = p.command(p.factor, path)
                with patch.object(apc, 'build') as link:
                    self.assertIn('MPARM001:', sample.build(args, 1))
                    link.assert_not_called()
                self.assertFalse((out/'build-result.json').exists())

    def test_header(self):
        p = self.p
        sample.write(p.delta, DELTA.replace('unit Delta;', 'unit Other;'))
        out, args = p.command(p.factor, p.delta)
        error = sample.build(args, 1)
        self.assertIn('MPARM001', error)
        self.assertIn('--unit: declared unit Other', error)
        self.assertFalse((out/'build-result.json').exists())

    def test_input_changed_after_link(self):
        p = self.p
        out, args = p.command(p.delta, p.factor)
        original = armbuild.build

        def changed(*args, **kwargs):
            result = original(*args, **kwargs)
            sample.write(p.delta, DELTA+'{changed}\n')
            return result

        with patch.object(armbuild, 'build', changed):
            self.assertIn('MPARM006:', sample.build(args, 1))
        for name in ('build-result.json', 'CheckBindings.bin', 'CheckBindings.hex', 'CheckBindings.elf'):
            self.assertFalse((out/name).exists())

    def test_no_mapping(self):
        p = self.p
        sample.write(p.project.parent/'CheckBindings.mpas', sample.MAIN.replace('Limit:=$0102;', 'Limit:=Amount;'))
        sample.write(p.old, sample.PROVIDER)
        out, args = sample.command(p.project, 'release')
        args[1:1] = ['--unit', str(p.delta)]
        sample.build(args, 0)
        data = json.loads((out/'build-result.json').read_bytes())
        self.assertNotIn('vendorUnits', data['mparmInvocation'])
        self.assertEqual(data['legacyProject']['additionalSources'], [str(p.delta)])


def linked():
    from arm_emulator import execute_target
    from compat.targets import get_target
    if not __debug__:
        raise RuntimeError('Assertions required')
    WORK.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix='matrix-', dir=WORK))
    rows = []
    for cpu in ('STM32F401CC', 'STM32F401RC'):
        p = Probe(root/cpu, cpu)
        for profile in ('debug', 'release'):
            out, args = p.command(p.delta, p.factor, profile=profile)
            for replay in (False, True):
                if replay:
                    args = ['mparm', '--output', str(out), *meta['driverArguments'], '--', *meta['legacyArguments']]
                    previous = meta['argumentsSha256'], data['sha256']
                assert 'MPARM005' in sample.build(args, 0)
                data = json.loads((out/'build-result.json').read_bytes())
                meta = data['mparmInvocation']
                assert data['target'] == cpu and data['profile'] == profile
                if replay:
                    assert previous == (meta['argumentsSha256'], data['sha256'])
                assert p.project.read_bytes() == p.raw
                assert data['sha256'] == sha256((out/'CheckBindings.bin').read_bytes()).hexdigest()
                assert meta['positionalSources'] == ['CheckBindings.mpas', 'Storage.mpas']
                assert data['legacyProject']['additionalSources'] == [str(x) for x in (p.delta,p.factor,p.own)]
                for row, path in zip(meta['extraUnits'], (p.delta,p.factor), strict=True):
                    assert row['source'] == str(path) and row['sha256'] == sha256(path.read_bytes()).hexdigest()
                listing = (out/'CheckBindings.disasm.txt').read_text('ascii')
                for symbol in ('FACTOR_$$_ADJUST', 'DELTA_$$_AMOUNT', 'STORAGE_$$_UPDATE'):
                    assert re.search(r'\bbl\s+\w+ <'+re.escape(symbol), listing), symbol
                values, stats = execute_target(out, 'CheckBindings', 4, 0x600D1340, get_target(cpu))
                assert values == [4, 0x8002000A, 0x8001FF08, 0] and not stats['mmio']
                rows.append(dict(cpu=cpu, profile=profile, replay=replay, sha256=data['sha256'],
                                 flash=data['flashBytes'], ram=data['staticRamBytes'], values=values))
    (root/'verified.json').write_text(json.dumps(rows, indent=2)+'\n', encoding='utf-8')
    print(root)


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
