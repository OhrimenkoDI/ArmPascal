"""Explicit operands for an excluded EXTERNAL unit must select the real declaration."""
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

WORK = ROOT/'build/cli-1401'
SPEC = '--external-contract=ARITHMETIC.emcl=Storage.mpas'


class Probe:
    def __init__(self, base, target='STM32F401CC'):
        project, old, own = sample.prepare(base, target, sample.PROVIDER)
        self.project, self.old, self.own = project, old, own
        self.cli = sample.write(base/'First location'/old.name, sample.DECL)
        self.fallback = sample.write(base/'Fallback'/old.name, sample.DECL)
        sample.write(project, project.read_text()+'[SEARCH_PATH]\nPath0=Fallback\n')
        old.unlink()

    def command(self, operand, *, profile='debug', use_cli=True, contract=True):
        out, args = sample.command(self.project, profile, self.own)
        if contract:
            args.insert(1, SPEC)
        args.pop()
        if use_cli:
            args.extend(['-SP', str(self.cli.parent)])
        if operand is not None:
            args.append(str(operand))
        return out, args


def reject(args, diagnostic='selected EXTERNAL declaration'):
    with patch.object(apc, 'build') as link:
        error = sample.build(args, 1)
        link.assert_not_called()
    if 'MPARM001:' not in error or diagnostic not in error:
        raise AssertionError(error)
    return error


class ContractPaths(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(folder.cleanup)
        self.p = Probe(Path(folder.name))

    def test_explicit_mismatch(self):
        p = self.p
        for operand in (p.old, p.fallback, 'Fallback/Storage.mpas', p.own):
            with self.subTest(operand=operand):
                out, args = p.command(operand)
                self.assertIn(str(p.cli), reject(args))
                self.assertFalse(out.exists())

    def test_plain_exclusion_preserves_order_check(self):
        p = self.p
        _, args = p.command(p.cli, contract=False)
        reject(args, 'match the order')

    def test_explicit_path_replay_cannot_switch_to_identical_declaration(self):
        p = self.p
        out, args = p.command(p.cli)
        sample.build(args, 0)
        marker = out/'build-result.json'
        old = marker.read_bytes()
        meta = json.loads(old)['mparmInvocation']
        replay = ['mparm', '--output', str(out), *meta['driverArguments'], '--', *meta['legacyArguments']]
        binary = (out/'CheckBindings.bin').read_bytes()
        self.assertEqual(p.cli.read_bytes(), p.fallback.read_bytes())
        p.cli.unlink()
        self.assertIn(str(p.fallback), reject(replay))
        self.assertFalse(marker.exists())
        invalid, = out.glob('build-result.*.invalid')
        self.assertEqual(invalid.read_bytes(), old)
        self.assertEqual((out/'CheckBindings.bin').read_bytes(), binary)

    def test_root_overrides_search(self):
        p = self.p
        sample.write(p.old, sample.DECL)
        self.assertIn(str(p.old), reject(p.command(p.cli)[1]))

    def test_two_contracts_follow_manifest_order_not_option_order(self):
        p = self.p
        base = p.project.parent
        sample.write(p.project, p.project.read_text().replace('File1=Storage.mpas',
                     'File1=Storage.mpas\nFile2=Offsets.mpas'))
        sample.write(base/'CheckBindings.mpas', sample.MAIN.replace('uses Storage;', 'uses Storage, Offsets;')
                     .replace('Limit:=$0102;', 'Limit:=OffsetValue;'))
        old = sample.write(p.fallback.parent/'Offsets.mpas', 'unit Offsets;\n'
                           'function OffsetValue: Word; external;\nimplementation end.\n')
        own = sample.write(p.own.parent/'Offsets.mpas', 'unit Offsets;\n'
                           'function OffsetValue: Word;\nimplementation\n'
                           'function OffsetValue: Word;\nbegin Result:=$0102; end;\nend.\n')
        out, args = p.command(p.cli)
        args[1:1] = ['--exclude-unit', 'Offsets.mpas', '--emcl-unit', 'Offset.emcl='+str(own),
                     '--external-contract=Offset.emcl=Offsets.mpas']
        args.extend(['Offset.emcl', str(old)])
        sample.build(args, 0)
        data = json.loads((out/'build-result.json').read_bytes())['mparmInvocation']
        selected = {row['library']: Path(row['externalContract']['path']) for row in data['vendorUnits']}
        self.assertEqual(selected, {'Offset.emcl': old, 'Arithmetic.emcl': p.cli})
        args[-1], args[-3] = args[-3], args[-1]
        reject(args)

    def test_two_exclusions_are_not_interchangeable(self):
        p = self.p
        sample.write(p.project, p.project.read_text().replace('File1=Storage.mpas',
                     'File1=Unused.mpas\nFile2=Storage.mpas'))
        out, args = p.command(p.cli)
        args[1:1] = ['--exclude-unit', 'Unused.mpas']
        args.insert(-1, 'Unused.mpas')
        sample.build(args, 0)
        args[-2], args[-1] = args[-1], args[-2]
        reject(args, 'match the order')
        self.assertFalse((out/'build-result.json').exists())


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
            reference = None
            for case, operand, cli in (
                    ('manifest', p.old.name, True), ('absolute', p.cli, True),
                    ('relative', 'First location/Storage.mpas', True),
                    ('configured', p.fallback, False), ('omitted', None, False)):
                out, args = p.command(operand, profile=profile, use_cli=cli)
                expected = p.cli if cli else p.fallback
                for replay in (False, True):
                    if replay:
                        args = ['mparm', '--output', str(out), *meta['driverArguments'], '--',
                                *meta['legacyArguments']]
                        before = meta['argumentsSha256']
                    assert 'MPARM005' in sample.build(args, 0)
                    report = json.loads((out/'build-result.json').read_bytes())
                    assert report['target'] == cpu and report['profile'] == profile
                    meta = report['mparmInvocation']
                    if replay:
                        assert meta['argumentsSha256'] == before
                    contract = meta['vendorUnits'][0]['externalContract']
                    assert Path(contract['path']) == expected
                    assert contract['sha256'] == sha256(expected.read_bytes()).hexdigest()
                    assert len(contract['matchedDeclarations']) == 4
                    image = (out/'CheckBindings.bin').read_bytes()
                    assert report['sha256'] == sha256(image).hexdigest()
                    if reference is None:
                        reference = image
                    assert image == reference
                    listing = (out/'CheckBindings.disasm.txt').read_text('ascii')
                    for label in (r'UPDATE\$WORD\$\$LONGWORD', 'CLEAR'):
                        assert len(re.findall(r'\bbl\s+\w+ <STORAGE_\$\$_'+label+'>', listing)) == 1
                    values, stats = execute_target(out, 'CheckBindings', 4, 0x600D1340, get_target(cpu))
                    assert values == [4, 0x80020007, 0x8001FF05, 0] and not stats['mmio']
                    rows.append(dict(cpu=cpu, profile=profile, case=case, replay=replay,
                                     sha256=report['sha256'], flash=len(image), ram=report['staticRamBytes'],
                                     compiler=report['compilerSha256'], values=values))
            print(cpu, profile, len(rows), flush=True)
    (root/'verified.json').write_text(json.dumps(rows, indent=2)+'\n', encoding='utf-8')
    print(root)


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
