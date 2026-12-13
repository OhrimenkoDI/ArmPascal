"""Ordinary VAR record contracts retain packing, field types and unit identity."""
from pathlib import Path
import json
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

WORK=ROOT/'build/cc-1501'
TYPES="""type
  TSample = Word;
  TPair = record
    Tag: Byte;
    Value: TSample;
    Count: DWord;
    Tail: Byte;
  end;
"""
API="""function Total(var Item:TPair):DWord;
"""
BODY="""function Total(var Item:TPair):DWord;
begin
  Result:=Item.Count + Item.Value + Item.Tag + Item.Tail;
end;
"""
MAIN="""program CheckBindings;
uses Storage;
var Results: array[0..4] of DWord;
    Pair:TPair;
begin
  Pair.Tag:=7;
  Pair.Value:=$8000;
  Pair.Tail:=13;
  Pair.Count:=$12340000;
  Results[0]:=Total(Pair);
  Pair.Value:=Pair.Value+19; Pair.Count:=Pair.Count+$10000;
  Results[1]:=Total(Pair);
  Results[2]:=Pair.Value;
  Results[3]:=SizeOf(TPair);
  Results[4]:=$600D1501;
  while true do;
end.
"""


def prepare(folder,target,profile,packed=False,extra=False,types=TYPES):
    if packed: types=types.replace('= record','= packed record')
    source='unit Storage;\n'+('uses Models;\n' if extra else types)+API+'implementation\n'+BODY+'end.\n'
    project,old,own=sample.prepare(folder,target,source)
    sample.write(old,source)
    sample.write(project.parent/'CheckBindings.mpas',MAIN.replace('uses Storage;', 'uses Storage, Models;') if extra else MAIN)
    out,cmd=sample.command(project,profile,own)
    units=[]
    if extra:
        unit=sample.write(folder/'Models.mpas','unit Models;\n'+types+'implementation end.\n')
        units.append(unit)
        cmd[1:1]=['--unit='+str(unit)]
    return (project,old.name,own),units,out,cmd


def source(declarations, api=API):
    return sample.scope('unit Storage;\n'+declarations+api+'implementation end.\n')


def models(name='Models', types=TYPES):
    return sample.scope('unit '+name+';\n'+types+'implementation end.\n')


PACKED = TYPES.replace('= record','= packed record')
NAMES = ['Total']
SYMBOL = 'STORAGE_$$_TOTAL$TPAIR$$LONGWORD'


class PublicPacked(unittest.TestCase):
    def test_owner_field_alias_and_packing(self):
        for types,kind in ((TYPES,'record'),(PACKED,'packed-record')):
            original = source('uses Models;')
            row, = compare_routines(original,original,NAMES,[models(types=types)])
            mode,record = row['shape'][1][0]
            self.assertEqual(mode,'var')
            self.assertEqual(record[:3],(kind,'models','tpair'))
            self.assertEqual(record[3][1],('value',('alias','models','tsample','word')))

    def test_identical_schema_from_other_owner_does_not_match(self):
        for types in (TYPES,PACKED):
            deps = [models(types=types),models('Other',types)]
            for declarations in ('uses Other;',types,'uses Models, Other;'):
                with self.subTest(declarations=declarations), self.assertRaisesRegex(CompatibilityError,'MP028'):
                    compare_routines(source('uses Models;'),source(declarations),NAMES,deps)

    def test_transitive_unit_is_not_in_scope(self):
        original = source('uses Other;')
        with self.assertRaisesRegex(CompatibilityError,'MP028'):
            compare_routines(original,original,NAMES,[models(),models('Other','uses Models;')])

    def test_mode_is_part_of_signature(self):
        for mode in ('','out ','const ','constref ','var var '):
            with self.subTest(mode=mode), self.assertRaisesRegex(CompatibilityError,'MP028'):
                compare_routines(source(TYPES),source(TYPES,API.replace('var ',mode)),NAMES)

    def test_packing_matters_even_if_all_offsets_coincide(self):
        aligned = 'type TPair=record Count:DWord; Value:Word; Tag:Byte; Tail:Byte; end;'
        for types in (aligned,TYPES):
            with self.assertRaisesRegex(CompatibilityError,'packed-record'):
                compare_routines(source(types),source(types.replace('=record','= record').replace('= record','= packed record')),NAMES)

    def test_no_packed_by_value_pointer_variant_or_var_scalar(self):
        for types,api in ((PACKED,API.replace('var ','')),
                          (PACKED+'PPair=^TPair;',API.replace('var Item:TPair','Item:PPair')),
                          (PACKED.replace('Tail: Byte;','case Byte of 0:(Tail:Byte);'),API),
                          (PACKED.replace('Tag: Byte;', 'Tag: ^Byte;'),API),
                          (PACKED.replace('Tag: Byte;', 'Tag: array[0..1] of Byte;'),API),
                          (TYPES,API.replace('TPair','Word'))):
            scope = source(types,api)
            with self.subTest(api=api,types=types), self.assertRaisesRegex(CompatibilityError,'MP028'):
                compare_routines(scope,scope,NAMES)

    def test_sibling_unit_cannot_add_an_ambiguous_record_to_the_program(self):
        WORK.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            for packed,types in ((False,TYPES),(True,PACKED)):
                folder = Path(tmp)/str(packed)
                args,_,_,_ = prepare(folder,'STM32F401CC','release',packed)
                unit = sample.write(folder/'Models.mpas','unit Models;\n'+types+'implementation end.\n')
                with self.assertRaisesRegex(CompatibilityError,'MP028: Ambiguous public CLI record: TPair'):
                    audit(*args,units=[unit])

    def test_external_remains_strict(self):
        for types in (TYPES,PACKED,'uses Models;'):
            with self.subTest(types=types), self.assertRaisesRegex(CompatibilityError,'MP028'):
                compare(source(types,API+'external;'),source(types),[models()])

    def test_mparm_rejects_different_packing_before_build(self):
        WORK.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            args,_,out,cmd = prepare(Path(tmp),'STM32F401CC','release',True)
            sample.write(args[2],'unit Storage;\n'+TYPES+API+'implementation\n'+BODY+'end.\n')
            with patch.object(armbuild,'build') as link:
                err = sample.build([cmd[0],'--all-public',*cmd[1:]],1)
                self.assertIn('MP028: Public routine contract Storage.Total',err)
                self.assertIn('packed-record',err)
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
            for packed,extra in ((False,False),(False,True),(True,False),(True,True)):
                case = ('packed' if packed else 'natural')+('-models' if extra else '-storage')
                args,units,out,cmd = prepare(WORK/'verified'/target/case,target,profile,packed,extra)
                before = audit(*args,units=units)
                contract = [cmd[0],'--all-public','--public-sha256='+before['contractSha256'],*cmd[1:]]
                assert 'MPARM005' in sample.build(contract,0)
                data = read(out)
                assert data['target']==target and data['profile']==profile
                assert data['sha256']==digest(out/'CheckBindings.bin')
                report = data['publicContract']
                assert report['contractSha256']==before['contractSha256']
                assert report['linked']['callPaths']['Total'][-1]==SYMBOL
                code = (out/'CheckBindings.disasm.txt').read_text('ascii')
                assert len(re.findall(r'\bbl\s+\w+ <'+re.escape(SYMBOL)+'>',code))==2
                body = re.search(r'^\w+ <'+re.escape(SYMBOL)+r'>:\n(.*?)(?:\n\n|\Z)',code,re.M|re.S)
                loads = re.findall(r'\b(ldr[bh]?)(?:\.w)?\s+r\d+, \[r\d+, #(\d+)\]',body[1])
                expected = ([('ldrb',str(i)) for i in range(8)] if packed else
                            [('ldrb','0'),('ldrb','8'),('ldrh','2'),('ldr','4')])
                assert sorted(loads)==sorted(expected),loads
                values,stats = execute_target(out,'CheckBindings',4,0x600D1501,get_target(target))
                assert values==[0x12348014,0x12358027,0x8013,8 if packed else 12] and not stats['mmio'],values
                rows.append(dict(target=target,profile=profile,case=case,sha256=data['sha256'],
                                 flash=data['flashBytes'],ram=data['staticRamBytes'],values=values,
                                 loads=loads,contractSha256=report['contractSha256']))
    (WORK/'verified.json').write_bytes((json.dumps(rows,indent=2)+'\n').encode())
    print('Verified',len(rows),'model runs')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
