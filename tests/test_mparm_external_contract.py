"""Opt-in EXTERNAL checks for mparm, including publication safety and ARM probes."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import test_external_contracts as sample
from test_external_storage import LEGACY, OWNED, PROGRAM
import compat.armbuild as armbuild
from compat.preprocessor import preprocess
from compat.device_flags import KNOWN_PREDEFINED

WORK = ROOT/'build/cc-1351'
SPEC = '--external-contract=Arithmetic.emcl=Storage.mpas'
BAD = sample.PROVIDER.replace('Shared: DWord', 'Shared: Byte')


def strict(args):
    return [args[0], SPEC, *args[1:]]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(out):
    return json.loads((out/'build-result.json').read_bytes())


def conditional(text, target):
    return text.replace('Shared: DWord;', '{$IFDEF '+target+'}{$IFDEF CheckWord}Shared: DWord;'
                        '{$ELSE}Shared: Byte;{$ENDIF}{$ELSE}Shared: Word;{$ENDIF}')


def flags(project):
    sample.write(project.parent/'Build.pld', 'CheckWord\n')
    sample.write(project, project.read_text()+'[PLDS]\nFile0=Build.pld\n')


class Contracts(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.project, self.old, self.own = sample.prepare(Path(tmp.name), 'STM32F401CC', sample.PROVIDER)
        self.out, self.options = sample.command(self.project, 'release', self.own)

    def rejected(self, options, code):
        with patch.object(armbuild, 'build') as link:
            errors = sample.build(options, 1)
            link.assert_not_called()
        self.assertIn(code, errors)
        self.assertFalse((self.out/'build-result.json').exists())
        return errors

    def test_strict_is_optional(self):
        sample.write(self.own, BAD)
        self.assertIn('MPARM005', sample.build(self.options, 0))
        meta = read(self.out)['mparmInvocation']
        self.assertNotIn('externalContract', meta['vendorUnits'][0])
        self.assertNotIn(SPEC, meta['driverArguments'])
        err = self.rejected(strict(self.options), 'MP028')
        self.assertIn('MPARM005', err)
        self.assertIn(str(self.own)+'(2,5)', err)

    def test_selectors(self):
        for spec in ('x', 'Arithmetic.emcl=Storage.inc', 'Other.emcl=Storage.mpas',
                     'Arithmetic.emcl=own/Storage.mpas', 'Arithmetic.emcl=Missing.mpas'):
            with self.subTest(spec=spec):
                self.rejected(['mparm', '--external-contract', spec, *self.options[1:]], 'MPARM001')
        self.rejected(strict(strict(self.options)), 'MPARM001')
        self.rejected(strict(sample.command(self.project, 'release')[1]), 'MPARM001')
        self.rejected(strict([self.options[0], self.options[1], *self.options[4:]]), 'MPARM001')
        self.old.rename(self.old.with_suffix('.absent'))
        self.rejected(strict(self.options), 'MPARM001')

    def test_unsupported(self):
        for text, code in (
                (sample.PROVIDER, 'MP028'),
                (sample.DECL.replace('unit Storage;', 'unit Storage; {$FPUTYPE UNKNOWN}'), 'MP028'),
                (sample.DECL.replace('Word; external;', 'Word external;'), 'MP028'),
                (sample.DECL.replace('external;', "external name 'Slot';"), 'MP028'),
                (sample.DECL.replace('X: Word', 'var X: Word'), 'MP028'),
                (sample.DECL.replace('unit Storage;', 'unit Storage; {$I private.inc}'), 'MP011'),
                (sample.DECL.replace('unit Storage;', 'unit Storage; uses Types;'), 'MP028')):
            with self.subTest(text=text):
                sample.write(self.old, text)
                self.rejected(strict(self.options), code)

    def test_errors_in_provider_include_keep_source_location(self):
        inc = sample.write(self.own.parent/'public.inc', 'Shared: Byte;\n')
        sample.write(self.own, sample.PROVIDER.replace('Shared: DWord;', '{$I public.inc}'))
        self.assertIn(str(inc)+'(1,1)', self.rejected(strict(self.options), 'PP006'))
        sample.write(inc, 'const Index=3;\n')
        sample.write(self.own, BAD.replace('unit Storage;', 'unit Storage; {$I public.inc}'))
        self.assertIn(str(self.own)+'(2,5)', self.rejected(strict(self.options), 'MP028'))

    def test_inactive_include_and_local_flags(self):
        before = '{$IFDEF AbsentFlag}{$I absent.inc}{$ENDIF}{$DEFINE ShortValue}'
        sample.write(self.old, sample.DECL.replace('Shared: DWord;', before+
                     '{$IFDEF ShortValue}Shared: Byte;{$ELSE}Shared: DWord;{$ENDIF}'))
        sample.write(self.own, sample.PROVIDER.replace('Shared: DWord;',
                     '{$IFDEF ShortValue}Shared: Byte;{$ELSE}Shared: DWord;{$ENDIF}'))
        self.assertIn('byte', self.rejected(strict(self.options), 'MP028'))

    def test_reject_ambiguous_manifest(self):
        sample.write(self.project, self.project.read_text()+'File2=Storage.mpas\n')
        self.assertIn('--external-contract', self.rejected(strict([*self.options, 'Storage.mpas']), 'MPARM001'))

    def test_contract_must_be_outside_output(self):
        options = strict(self.options)
        options[options.index('--output')+1] = str(self.old.parent)
        errors = self.rejected(options, 'MPARM001')
        self.assertIn('outside output directory', errors)
        self.assertEqual(self.old.read_text(), sample.DECL)

    def test_function_type_is_not_a_routine(self):
        sample.write(self.own, sample.PROVIDER.replace('function Update', 'type Update=function', 1))
        self.assertIn('declaration kind', self.rejected(strict(self.options), 'MP028'))

    def test_replay_pld_and_utf8_bom(self):
        flags(self.project)
        text = conditional(sample.DECL, 'STM32F401CC')
        self.old.write_bytes(text.encode('utf-8-sig'))
        self.assertIn('MPARM005', sample.build(strict(self.options), 0))
        meta = read(self.out)['mparmInvocation']
        contract = meta['vendorUnits'][0]['externalContract']
        self.assertEqual(contract['sha256'], digest(self.old))
        self.assertIn(SPEC, meta['driverArguments'])
        replay = ['mparm', '--output', str(self.out), *meta['driverArguments'], '--', *meta['legacyArguments']]
        self.assertIn('MPARM005', sample.build(replay, 0))
        self.assertEqual(read(self.out)['mparmInvocation']['argumentsSha256'], meta['argumentsSha256'])
        sample.write(self.project.parent/'Build.pld', 'OtherFlag\n')
        self.assertIn('byte', self.rejected(replay, 'MP028'))

    def test_before_lock(self):
        original = sample.apc.build

        def changed(*args, **kwargs):
            sample.write(self.old, sample.DECL+'{edit}')
            return original(*args, **kwargs)

        with patch.object(sample.apc, 'build', changed):
            self.rejected(strict(self.options), 'MPARM006')

    def post_link(self, change):
        original = armbuild.build

        def changed(*args, **kwargs):
            result = original(*args, **kwargs)
            change()
            return result

        with patch.object(armbuild, 'build', changed):
            errors = sample.build(strict(self.options), 1)
        self.assertIn('MPARM006', errors)
        self.assertFalse((self.out/'build-result.json').exists())
        for ext in ('.elf', '.bin', '.hex'):
            self.assertFalse((self.out/('CheckBindings'+ext)).exists())
            self.assertTrue(list(self.out.glob('CheckBindings'+ext+'.*.invalid')))
        return errors

    def test_modified_contract_after_link(self):
        self.post_link(lambda: sample.write(self.old, sample.DECL+'{edited}'))

    def test_identical_contract_with_changed_path_after_link(self):
        sample.write(self.project, self.project.read_text()+'[SEARCH_PATH]\nPath0=fallback\n')
        (self.old.parent/'fallback').mkdir()
        self.old.rename(self.old.parent/'fallback'/self.old.name)
        errors = self.post_link(lambda: sample.write(self.old, sample.DECL))
        self.assertIn('EXTERNAL declaration selection changed', errors)


def linked():
    from arm_emulator import execute_target
    from compat.targets import get_target
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = []
    for target in ('STM32F401CC', 'STM32F401RC'):
        for scenario in ('scalar', 'record'):
            scalar = scenario == 'scalar'
            folder = WORK/'after'/scenario/target
            project, old, own = sample.prepare(folder, target, sample.PROVIDER if scalar else OWNED)
            if scalar:
                flags(project)
                sample.write(old, conditional(sample.DECL, target))
                sample.write(own, conditional(sample.PROVIDER, target))
            else:
                sample.write(old, LEGACY)
                sample.write(folder/'CheckBindings.mpas', PROGRAM.replace('Dispatch;', 'CheckBindings;'))
            for profile in ('debug', 'release'):
                out, options = sample.command(project, profile, own)
                assert 'MPARM005' in sample.build(strict(options), 0)
                meta = read(out)
                assert meta['target'] == target and meta['profile'] == profile
                assert meta['sha256'] == digest(out/'CheckBindings.bin')
                rule = meta['mparmInvocation']['vendorUnits'][0]
                contract = rule['externalContract']
                assert contract['flags'] == meta['preprocessing']['flags']
                assert target.lower() in contract['flags']
                assert not contract['checkedBinaryABI'] and not contract['checkedImplementation']
                assert (contract['sha256'],rule['sha256']) == (digest(old),digest(own))
                assert len(contract['matchedDeclarations']) == (4 if scalar else 2)
                for path, key in ((old, 'activeDeclarationSha256'), (own, 'activeReplacementSha256')):
                    text, _ = preprocess(path.read_bytes().decode(), str(path), contract['flags'],
                                         known_flags=KNOWN_PREDEFINED)
                    assert contract[key] == sha256(text.encode()).hexdigest()
                code = (out/'CheckBindings.disasm.txt').read_text('ascii')
                entry = r'STORAGE_\$\$_STEP\$PBYTE\$\$BYTE'
                if scalar:
                    for label in (r'UPDATE\$WORD\$\$LONGWORD','CLEAR'):
                        assert len(re.findall(r'\bbl\s+\w+ <STORAGE_\$\$_'+label+'>',code)) == 1
                else:
                    assert len(re.findall(r'\bbl\s+\w+ <'+entry+'>',code)) == 2
                    body = re.search(r'^\w+ <'+entry+r'>:\n(.*?)(?:\n\n|\Z)', code, re.M | re.S)
                    assert body and re.search(r'\bblx\s+r\d+', body[1])
                marker = 0x600D1340 if scalar else 0x600D1102
                values, _ = execute_target(out, 'CheckBindings', 4, marker, get_target(target))
                assert values == ([4,0x80020007,0x8001FF05,0] if scalar else [8,42,47,19]), values
                rows.append(dict(target=target,profile=profile,scenario=scenario,values=values,
                                 sha256=meta['sha256'],flash=meta['flashBytes'],ram=meta['staticRamBytes']))
    (WORK/'verified.json').write_bytes((json.dumps(rows,indent=2)+'\n').encode())
    print('Verified', len(rows), 'images')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
