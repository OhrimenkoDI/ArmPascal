"""Public Pascal ABI checks for records, nominal pointees and local scalar aliases."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import test_external_contracts as sample
from compat import armbuild
from compat.external_contracts import compare, compare_routines
from compat.frontend import CompatibilityError
from compat.public_contracts import audit
from test_mparm_external_contract import digest, read

WORK = ROOT/'build/cc-1451'
TYPES="""type
  TSample = Word;
  TPair = record
    Flag: Byte;
    Value: TSample;
    Bias: Integer;
    Count: DWord;
  end;
  PPair = ^TPair;
  PSample = ^TSample;
"""
API="""function Total(Item:TPair):DWord;
procedure Shift(Item:PPair; N:TSample);
function Increment(Cell:PSample):TSample;
"""
BODY="""function Total(Item:TPair):DWord;
begin
  Result:=Item.Count + Item.Value + Item.Flag - Word(-Item.Bias);
end;
procedure Shift(Item:PPair; N:TSample);
begin
  Item^.Value:=Item^.Value+N;
  Item^.Count:=Item^.Count+$10000;
end;
function Increment(Cell:PSample):TSample;
begin
  Cell^:=Cell^+11;
  Result:=Cell^;
end;
"""
OWN='unit Storage;\n'+TYPES+API+'implementation\n'+BODY+'end.\n'
MAIN="""program CheckBindings;
uses Storage;
var Results: array[0..4] of DWord;
    Pair:TPair;
begin
  Pair.Flag:=7;
  Pair.Value:=$8000;
  Pair.Bias:=-3;
  Pair.Count:=$12340000;
  Results[0]:=Total(Pair);
  Shift(@Pair,13);
  Results[1]:=Total(Pair);
  Results[2]:=Increment(@Pair.Value);
  Results[3]:=SizeOf(TPair);
  Results[4]:=$600D1451;
  while true do;
end.
"""
def prepare(folder,target,profile,own=OWN,main=MAIN):
    project,old,provider=sample.prepare(folder,target,own)
    sample.write(old,own)
    sample.write(project.parent/'CheckBindings.mpas',main)
    out,cmd=sample.command(project,profile,provider)
    return (project,old.name,provider),out,cmd


POINTERS="""unit Storage;
procedure Bump(A:^Byte; B:^Word; C:^DWord; D:^Integer);
implementation
procedure Bump(A:^Byte; B:^Word; C:^DWord; D:^Integer);
begin
  A^:=A^+1;
  B^:=B^+2;
  C^:=C^+3;
  D^:=D^-4;
end;
end.
"""
PM="""program CheckBindings;
uses Storage;
var Results: array[0..4] of DWord;
    X:Byte; Y:Word; Z:DWord; W:Integer;
begin
  X:=$80;Y:=$8000;Z:=$80000000;W:=-128;
  Bump(@X,@Y,@Z,@W);
  Results[0]:=DWord(X);
  Results[1]:=Y;
  Results[2]:=Z;
  Results[3]:=Word(-W);
  Results[4]:=$600D1451;
  while true do;
end.
"""
def named():
    source=POINTERS
    tags=''
    for i,typ in enumerate(('Byte','Word','DWord','Integer')):
        source=source.replace('^'+typ,'TCell'+str(i))
        tags+='type TCell'+str(i)+'=^'+typ+';\n'
    return source.replace('unit Storage;\n','unit Storage;\n'+tags)


SWAPPED = OWN.replace('Value: TSample;\n    Bias: Integer;', 'Bias: Integer;\n    Value: TSample;')
TOTAL = 'STORAGE_$$_TOTAL$TPAIR$$LONGWORD'
SHIFT = 'STORAGE_$$_SHIFT$PPAIR$WORD'
INC = 'STORAGE_$$_INCREMENT$PSAMPLE$$WORD'
BUMP = 'STORAGE_$$_BUMP$PBYTE$PWORD$PLONGWORD$PSMALLINT'


def check(old,new,*names):
    return compare_routines(sample.scope(old),sample.scope(new),names)


class PublicCompound(unittest.TestCase):
    def test_record_and_pointer_include_complete_field_layout(self):
        total,shift,increment = check(OWN,OWN,'Total','Shift','Increment')
        signature = total['shape'][1][0]
        self.assertEqual(signature[:3],('record','storage','tpair'))
        self.assertEqual(signature[3],(('flag',('byte',)),('value',('alias','storage','tsample','word')),
                                       ('bias',('integer',)),('count',('dword',))))
        self.assertEqual(shift['shape'][1][0],('pointer','storage','ppair',signature))
        self.assertEqual(increment['shape'][2],('alias','storage','tsample','word'))

    def test_layout_mismatch_is_rejected_even_for_pointer_only_contract(self):
        for other in (SWAPPED, OWN.replace('Flag: Byte;', 'Flag: Word;'), OWN.replace('Bias: Integer;', 'Bias: Word;'),
                      OWN.replace('Bias:', 'Offset:'), OWN.replace('Count: DWord;', 'Count: LongInt;'),
                      OWN.replace('TPair','TOther'), OWN.replace('TSample = Word;', 'TSample = Integer;')):
            for name in ('Total','Shift'):
                with self.subTest(name=name,other=other), self.assertRaisesRegex(CompatibilityError,'MP028'):
                    check(OWN,other,name)

    def test_no_hidden_record_modes(self):
        for old,new in (('= record','= packed record'),('Bias: Integer;', 'Bias: array[0..1] of Byte;'),
                        ('Flag: Byte;', 'Flag,Kind: Byte;'),('Flag: Byte;', 'Flag: ^Byte;'),
                        ('Flag: Byte;', 'Count: Byte;'),('Flag: Byte;', 'Flag: record X:Byte; end;'),
                        ('Count: DWord;', 'case Byte of 0:(Count: DWord);'),
                        ('TSample = Word;', 'TBase=Word; TSample=TBase;')):
            source = OWN.replace(old,new)
            with self.subTest(new=new), self.assertRaisesRegex(CompatibilityError,'MP028'):
                check(source,source,'Shift')

    def test_parameter_mode_and_pointer_target(self):
        for old,new in (('Item:PPair','var Item:PPair'),('Item:PPair','const Item:PPair'),
                        ('Item:PPair','Item:TPair'),('Item:PPair','Item:^TPair'),
                        ('PPair = ^TPair;', 'PPair = ^PSample;'),('PPair = ^TPair;', 'PPair = ^PPair;'),
                        ('PPair = ^TPair;', 'PPair = ^Unknown;')):
            with self.subTest(new=new), self.assertRaisesRegex(CompatibilityError,'MP028'):
                check(OWN,OWN.replace(old,new),'Shift')

    def test_pointer_name_and_base_are_distinct(self):
        for other in (OWN.replace('^TSample','^Word'),OWN.replace('^TSample','^Byte'),
                      OWN.replace('PSample','PChanged'),OWN.replace('Cell:PSample','Cell:^Word')):
            with self.subTest(other=other), self.assertRaisesRegex(CompatibilityError,'MP028'):
                check(OWN,other,'Increment')
        with self.assertRaisesRegex(CompatibilityError,'MP028'):
            check(POINTERS,named(),'Bump')
        with self.assertRaisesRegex(CompatibilityError,'MP028'):
            check(POINTERS,POINTERS.replace('B:^Word','B:^Integer'),'Bump')

    def test_record_and_pointer_results_are_unverified(self):
        for typ in ('TPair','PPair','PSample'):
            source = OWN.replace('Total(Item:TPair):DWord','Total(Item:TPair):'+typ)
            with self.subTest(typ=typ), self.assertRaisesRegex(CompatibilityError,'MP028'):
                check(source,source,'Total')

    def test_strict_external_does_not_inherit_public_changes(self):
        for signature in ('procedure Verify(X:TPair);','procedure Verify(X:PPair);',
                          'procedure Verify(X:^Word);','function Verify(X:TSample):TSample;'):
            old = 'unit Storage;\n'+TYPES+signature+' external;\nimplementation end.'
            new = old.replace(' external;','')
            with self.subTest(signature=signature), self.assertRaisesRegex(CompatibilityError,'MP028'):
                compare(sample.scope(old),sample.scope(new))

    def test_reject_swapped_fields_before_target_build(self):
        WORK.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            args,out,cmd = prepare(Path(tmp),'STM32F401CC','release')
            sample.write(args[2],SWAPPED)
            with patch.object(armbuild,'build') as link:
                err = sample.build([cmd[0],'--public-routine=Shift',*cmd[1:]],1)
                self.assertIn(str(args[2])+'(13,11) Error: MP028',err)
                self.assertIn('Public routine contract Storage.Shift',err)
                link.assert_not_called()
            self.assertFalse((out/'build-result.json').exists())


def linked():
    from arm_emulator import execute_target
    from compat.targets import get_target
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = []
    for target in ('STM32F401CC','STM32F401RC'):
        for profile in ('debug','release'):
            for case,unit,program in (('record',OWN,MAIN), ('swapped',SWAPPED,MAIN),
                                      ('direct',POINTERS,PM),('named',named(),PM)):
                folder = WORK/'verified'/target/case
                args,out,cmd = prepare(folder,target,profile,unit,program)
                before = audit(*args)
                contract = [cmd[0],'--all-public','--public-sha256='+before['contractSha256'],*cmd[1:]]
                assert 'MPARM005' in sample.build(contract,0)
                data = read(out)
                assert data['target']==target and data['profile']==profile
                assert data['sha256']==digest(out/'CheckBindings.bin')
                report = data['publicContract']
                paths = report['linked']['callPaths']
                assert report['contractSha256']==before['contractSha256']
                code = (out/'CheckBindings.disasm.txt').read_text('ascii')
                record = case in ('record','swapped')
                if record:
                    assert [paths[key][-1] for key in ('Total','Shift','Increment')]==[TOTAL,SHIFT,INC]
                    assert len(re.findall(r'\bbl\s+\w+ <'+re.escape(TOTAL)+'>',code))==2
                    body = re.search(r'^\w+ <'+re.escape(SHIFT)+r'>:\n(.*?)(?:\n\n|\Z)',code,re.M|re.S)
                    offset = 2 if case=='record' else 4
                    for opcode in ('ldrh','strh'):
                        assert body and re.search(r'\b'+opcode+r'(?:\.w)?\s+r\d+, \[r\d+, #'+str(offset)+r'\]',body[1]),body
                    expected = [0x12348004,0x12358011,0x8018,12]
                else:
                    assert paths['Bump'][-1]==BUMP
                    assert re.search(r'\bbl\s+\w+ <'+re.escape(BUMP)+'>',code)
                    expected = [129,32770,0x80000003,132]
                values,stats = execute_target(out,'CheckBindings',4,0x600D1451,get_target(target))
                assert values==expected and not stats['mmio'],values
                rows.append(dict(target=target,profile=profile,case=case,sha256=data['sha256'],
                                 flash=data['flashBytes'],ram=data['staticRamBytes'],values=values,
                                 callPaths=paths,contractSha256=report['contractSha256']))
            original,swapped,direct,aliases = rows[-4:]
            # Same call symbols and SizeOf do not imply the same field layout.
            assert original['callPaths']==swapped['callPaths'] and original['sha256']!=swapped['sha256']
            assert direct['callPaths']==aliases['callPaths'] and direct['sha256']==aliases['sha256']
    (WORK/'verified.json').write_bytes((json.dumps(rows,indent=2)+'\n').encode())
    print('Verified',len(rows),'model runs')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
