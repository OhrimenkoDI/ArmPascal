"""Verify imported scalar aliases and strict EXTERNAL checks without linking vendor code."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import test_external_contracts as sample
from compat.external_contracts import compare, compare_routines
from compat.frontend import CompatibilityError
from test_mparm_external_contract import digest, read, strict

WORK = ROOT/'build/cc-1401'
HELPERS = """unit Helpers;
uses OffsetUnit;
type TCount = Word;
function Amount(X:TCount):DWord;
implementation
function Amount(X:TCount):DWord;
begin Result:=X+Offset(); end;
end.
"""
OFFSET = """unit OffsetUnit;
function Offset:Word;
implementation
function Offset:Word;
begin Result:=$107; end;
end.
"""
DECL = (sample.DECL.replace('unit Storage;', 'unit Storage; uses Helpers;')
        .replace('X: Word','X: TCount')
        .replace('implementation', 'function Echo(C: Char):Char; external;\nimplementation'))
PROVIDER = (sample.PROVIDER.replace('unit Storage;', 'unit Storage; uses Helpers;')
            .replace('Value: Word','Value: TCount').replace('Shared+Value','Shared+Amount(Value)')
            .replace('implementation', 'function Echo(X: Char):Char;\nimplementation\n'
                     'function Echo(X: Char):Char;\nbegin Result:=X;end;'))
MAIN = sample.MAIN.replace('Shared+Limit;', 'Shared+Limit+Byte(Echo(Char($E3)));')


def fixture(folder, target, profile):
    project, old, own = sample.prepare(folder, target, PROVIDER)
    sample.write(project, project.read_text()+'File2=Helpers.mpas\nFile3=OffsetUnit.mpas\n')
    sample.write(old, DECL)
    sample.write(folder/'CheckBindings.mpas', MAIN)
    sample.write(folder/'Helpers.mpas', HELPERS.replace('= Word;', '= {$IFDEF '+target+'}Word{$ELSE}Byte{$ENDIF};'))
    sample.write(folder/'OffsetUnit.mpas', OFFSET)
    out, cmd = sample.command(project, profile, own)
    return out, strict([*cmd,'Helpers.mpas','OffsetUnit.mpas'])


class Imports(unittest.TestCase):
    def checked(self, old=DECL, own=PROVIDER, deps=(HELPERS,OFFSET)):
        return compare(sample.scope(old),sample.scope(own),[sample.scope(src) for src in deps])

    def test_owner_preserved_and_case_insensitive(self):
        actual = self.checked(own=PROVIDER.replace('Helpers','heLPers').replace('TCount','TCOUNT'))
        self.assertEqual(actual[2]['shape'],('function',(('alias','helpers','tcount','word'),),'dword'))
        self.assertEqual(actual[4]['shape'],('function',('char',),'char'))

    def test_missing_repeated_or_cyclic_unit(self):
        for deps in ((),(HELPERS,), (HELPERS,HELPERS,OFFSET),
                     (HELPERS,OFFSET.replace('OffsetUnit;', 'OffsetUnit; uses Helpers;')),
                     (HELPERS,OFFSET.replace('OffsetUnit;', 'OffsetUnit; uses Storage;'))):
            with self.subTest(deps=deps), self.assertRaisesRegex(CompatibilityError,'MP028'):
                self.checked(deps=deps)

    def test_ambiguous_types_and_shadowed_primitives(self):
        for helper in ('type Word=Byte;', 'type Char=Byte;', 'var Update:Word;',
                       'type TCount=DWord;', 'function Import:Word;external;'):
            with self.subTest(helper=helper), self.assertRaisesRegex(CompatibilityError,'MP028'):
                self.checked(deps=(HELPERS.replace('type TCount =',helper+' type TCount ='),OFFSET))

    def test_different_owner_even_if_underlying_equal(self):
        other = HELPERS.replace('unit Helpers;', 'unit Other;')
        with self.assertRaisesRegex(CompatibilityError, 'expected'):
            self.checked(own=PROVIDER.replace('uses Helpers;','uses Other;'),deps=(other,HELPERS,OFFSET))
        with self.assertRaisesRegex(CompatibilityError, 'Ambiguous'):
            self.checked(own=PROVIDER.replace('uses Helpers;','uses Helpers, Other;'),deps=(other,HELPERS,OFFSET))

    def test_no_alias_guessing(self):
        for name in ('Word','^Word','Integer'):
            with self.subTest(name=name), self.assertRaisesRegex(CompatibilityError,'MP028'):
                self.checked(own=PROVIDER.replace('TCount',name))
        for declaration in ('array[0..1] of Byte', 'TOther', '^Word'):
            with self.subTest(declaration=declaration), self.assertRaisesRegex(CompatibilityError,'MP028'):
                self.checked(deps=(HELPERS.replace('TCount = Word','TOther=Word; TCount='+declaration),OFFSET))

    def test_char_distinct_from_byte(self):
        with self.assertRaisesRegex(CompatibilityError,'MP028'):
            self.checked(own=PROVIDER.replace('Char','Byte'))

    def test_only_direct_visibility(self):
        with self.assertRaisesRegex(CompatibilityError,'MP028'):
            self.checked(deps=(HELPERS.replace('type TCount = Word;', ''),
                               OFFSET.replace('function Offset:Word;', 'type TCount=Word; function Offset:Word;',1)))

    def test_public_routine_audit_is_separate(self):
        source = sample.scope(sample.DECL.replace('unit Storage;', 'unit Storage; procedure Inspect;'))
        implementation = sample.scope('unit Storage; procedure Inspect; implementation end.')
        self.assertEqual(len(compare_routines(source,implementation,['Inspect'])),1)
        with self.assertRaisesRegex(CompatibilityError,'4 of 4'):
            compare(source,implementation)
        for names in ([],['Inspect','inspect'],['Update'],['Shared'],['Unknown']):
            with self.assertRaisesRegex(CompatibilityError,'MP028'):
                compare_routines(source,implementation,names)

    def test_cli_dependencies(self):
        WORK.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            folder = Path(tmp)
            fixture(folder,'STM32F401CC','debug')
            cmd = [sys.executable,'-B','-m','compat.external_contracts',str(folder/'Storage.mpas'),
                   '--replacement',str(folder/'own/Storage.mpas'),'--dependency',str(folder/'Helpers.mpas'),
                   '--define','STM32F401CC']
            missing = subprocess.run(cmd,cwd=ROOT,text=True,capture_output=True)
            self.assertEqual(missing.returncode,1)
            self.assertIn('offsetunit',missing.stderr)
            ok = subprocess.run([*cmd,'--dependency',str(folder/'OffsetUnit.mpas')],cwd=ROOT,text=True,capture_output=True)
            self.assertEqual(ok.returncode,0,ok.stderr)
            self.assertEqual(len(json.loads(ok.stdout)['matchedDeclarations']),5)


def linked():
    from arm_emulator import execute_target
    from compat.targets import get_target
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = []
    for target in ('STM32F401CC', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            out, cmd = fixture(WORK/'neutral'/target,target,profile)
            assert 'MPARM005' in sample.build(cmd,0)
            meta = read(out)
            assert meta['target'] == target and meta['profile'] == profile
            assert meta['sha256'] == digest(out/'CheckBindings.bin')
            mparm = meta['mparmInvocation']
            contract = mparm['vendorUnits'][0]['externalContract']
            assert contract['flags'] == meta['preprocessing']['flags']
            assert contract['matchedDeclarations'][2]['shape'] == [
                'function', [['alias','helpers','tcount','word']], 'dword']
            assert contract['matchedDeclarations'][4]['shape'] == ['function',['char'],'char']
            inputs = {Path(row['path']).name: row for row in mparm['resolvedInputs']['sources']}
            for name in ('Helpers.mpas','OffsetUnit.mpas'):
                assert inputs[name]['sha256'] == digest(Path(inputs[name]['path']))
            code = (out/'CheckBindings.disasm.txt').read_text('ascii')
            for label in ('STORAGE_$$_UPDATE$WORD$$LONGWORD', 'STORAGE_$$_ECHO$CHAR$$CHAR',
                          'HELPERS_$$_AMOUNT$WORD$$LONGWORD', 'OFFSETUNIT_$$_OFFSET$$WORD', 'STORAGE_$$_CLEAR'):
                assert len(re.findall(r'\bbl\s+\w+ <'+re.escape(label)+'>',code)) == 1, label
            values, _ = execute_target(out, 'CheckBindings', 4, 0x600D1340, get_target(target))
            assert values == [4,0x8002010E,0x8002000C,0xE3], values
            rows.append(dict(target=target,profile=profile,values=values,
                             sha256=meta['sha256'],flash=meta['flashBytes'],ram=meta['staticRamBytes']))
    (WORK/'verified.json').write_bytes((json.dumps(rows,indent=2)+'\n').encode())
    print('Verified', len(rows), 'neutral images')

if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
