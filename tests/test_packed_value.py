"""Check packed value copies and grouped field addresses."""
from pathlib import Path
import json
import re
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import test_external_contracts as sample
from compat.external_contracts import compare, compare_routines
from compat.frontend import CompatibilityError, translate
from compat.public_contracts import audit
from test_mparm_external_contract import digest, read

from test_public_packed import SYMBOL, source, NAMES

WORK = ROOT/'build/cc-1511'
TYPES = """type TPair = packed record
    Tag: Byte;
    Value: Word;
    Count: DWord;
    Tail: Byte;
  end;
"""
API = 'function Total(Item:TPair):DWord;\n'
BODY = """function Total(Item:TPair):DWord;
begin
  Item.Count:=Item.Count+$10000;
  Item.Value:=Item.Value+1;
  Result:=Item.Count + Item.Value + Item.Tag + Item.Tail;
end;
"""
MAIN = """program CheckBindings;
uses Storage;
type TWrap=packed record Prefix:Byte; Pair:TPair; Suffix:Byte; end;
var Results: array[0..7] of DWord;
    Holder:TWrap;
begin
  Holder.Prefix:=$42;
  Holder.Suffix:=$C1;
  Holder.Pair.Tag:=7;
  Holder.Pair.Value:=$8000;
  Holder.Pair.Tail:=13;
  Holder.Pair.Count:=$12340000;
  Results[0]:=Total(Holder.Pair);
  Holder.Pair.Value:=Holder.Pair.Value+19;
  Holder.Pair.Count:=Holder.Pair.Count+$10000;
  Results[1]:=Total(Holder.Pair);
  Results[2]:=Holder.Pair.Value;
  Results[3]:=Holder.Pair.Count;
  Results[4]:=SizeOf(TPair);
  Results[5]:=Holder.Prefix;
  Results[6]:=Holder.Suffix;
  Results[7]:=$600D1511;
  while true do;
end.
"""


def sized(size):
    return TYPES.replace('    Tail:', ''.join(f'    B{i}: Byte;\n' for i in range(size-8))+'    Tail:')


def prepare(folder,target,profile,size,extra):
    decl = 'uses Models;\n' if extra else sized(size)
    unit = 'unit Storage;\n'+decl+API+'implementation\n'+BODY+'end.\n'
    project,old,own = sample.prepare(folder,target,unit)
    sample.write(old,unit)
    sample.write(folder/'CheckBindings.mpas',MAIN.replace('uses Storage;', 'uses Storage, Models;') if extra else MAIN)
    out,cmd = sample.command(project,profile,own)
    units = []
    if extra:
        model = sample.write(folder/'Models.mpas','unit Models;\n'+sized(size)+'implementation end.\n')
        units.append(model)
        cmd[1:1] = ['--unit='+str(model)]
    return (project,old.name,own),units,out,cmd


class PackedValue(unittest.TestCase):
    def test_grouped_addresses_stay_guarded(self):
        for root in ('Item','(Item)','((Item))'):
            for expr in ('@'+root+'.Value', '@('+root+'.Count)', '@(('+root+'.Value))',
                         'Mutate('+root+'.Count)', 'Mutate(('+root+'.Value))'):
                for mode in ('','var '):
                    with self.subTest(expr=expr,mode=mode), self.assertRaisesRegex(CompatibilityError,'MP020'):
                        statement = 'P:='+expr if expr.startswith('@') else expr
                        translate('program P;'+TYPES+'procedure F('+mode+'Item:TPair);var P:^Word;begin '+statement+';end;begin end.')

    def test_nested_root_and_grouped_byte(self):
        prefix = 'program P;'+TYPES+'type W=packed record Tag:Byte; Pair:TPair; end; var Box:W;begin '
        for expr in ('P:=@((Box).Pair).Count','Mutate(((Box).Pair).Value)','P:=@(((Box).Pair).Count)'):
            with self.subTest(expr=expr), self.assertRaisesRegex(CompatibilityError,'MP020'):
                translate(prefix+expr+';end.')
        translate(prefix+'P:=@((Box).Pair).Tag; X:=((Box).Pair).Count+1;end.')

    def test_value_and_reference_not_interchangeable(self):
        for size in (8,9,16):
            by_value = source(sized(size),API)
            by_ref = source(sized(size),API.replace('Item:', 'var Item:'))
            with self.assertRaisesRegex(CompatibilityError,'MP028'):
                compare_routines(by_value,by_ref,NAMES)
            row, = compare_routines(by_value,by_value,NAMES)
            self.assertEqual(row['shape'][1][0][0],'packed-record')

    def test_unsupported_layouts_and_parameter_modes(self):
        for decl in (sized(17),TYPES.replace('Word;', 'Integer;'),TYPES.replace('Word;', 'string[4];'),
                     TYPES.replace('Tail: Byte;','case Byte of 0:(Tail:Byte);'),
                     TYPES.replace('Tag: Byte;', 'Tag: array[0..1] of Byte;'),
                     'type Alias=Word;'+TYPES.replace('Value: Word;', 'Value: Alias;')):
            with self.subTest(decl=decl):
                scope = source(decl,API)
                with self.assertRaisesRegex(CompatibilityError,'MP028'):
                    compare_routines(scope,scope,NAMES)
                with self.assertRaisesRegex(CompatibilityError,'MP016'):
                    translate('program P;'+decl+'procedure F(Item:TPair);begin end;begin end.')
        for mode in ('const','out','constref'):
            with self.subTest(mode=mode), self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate('program P;'+TYPES+'procedure F('+mode+' Item:TPair);begin end;begin end.')

    def test_external_and_pointers_remain_unsupported(self):
        with self.assertRaisesRegex(CompatibilityError,'MP028'):
            compare(source(TYPES,API+'external;'),source(TYPES,API))
        with self.assertRaisesRegex(CompatibilityError,'MP020'):
            translate('program P;'+TYPES+'type PPair=^TPair;begin end.')


def checked_model(out,target,size):
    from arm_emulator import execute_target
    import arm_emulator
    from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
    from unicorn.arm_const import UC_ARM_REG_PC
    from compat.targets import get_target
    syms = (out/'CheckBindings.symbols.txt').read_text('ascii').splitlines()
    base = int(next(row.split()[0] for row in syms if row.endswith('_HOLDER')),16)+1
    assert base%4 == 1
    reads,invalid = [],[]
    def memory(cpu,access,addr,width,value,user):
        if addr%min(width,4):
            invalid.append((hex(cpu.reg_read(UC_ARM_REG_PC)),hex(addr),width))
        if base<=addr<base+size and access==UC_MEM_READ:
            reads.append((addr-base,width))
    original = arm_emulator.Uc
    def cpu(*args,**kwargs):
        instance = original(*args,**kwargs)
        initialize = instance.ctl_set_cpu_model
        def setup(model):
            initialize(model)
            instance.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
        instance.ctl_set_cpu_model = setup
        return instance
    with patch.object(arm_emulator,'Uc',cpu):
        values,stats = execute_target(out,'CheckBindings',7,0x600D1511,get_target(target))
    assert not invalid and not stats['mmio'],invalid
    assert all(width==1 for offset,width in reads),reads
    assert sorted(reads[:size])==[(i,1) for i in range(size)],reads
    assert values==[0x12358015,0x12368028,0x8013,0x12350000,size,0x42,0xC1],values
    return values,reads


def linked():
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = []
    for target in ('STM32F401CC','STM32F401RC'):
        for profile in ('debug','release'):
            for size in (8,9,16):
                for extra in (False,True):
                    folder=WORK/'verified'/target/(str(size)+('-models' if extra else '-storage'))
                    args,units,out,cmd = prepare(folder,target,profile,size,extra)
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
                    body = re.search(r'^\w+ <'+re.escape(SYMBOL)+r'>:\n(.*?)(?:\n\n|\Z)',code,re.M|re.S)[1]
                    assert len(re.findall(r'\bstrb\b',body))>=6 and len(re.findall(r'\bldrb\b',body))>=8,body
                    values,reads = checked_model(out,target,size)
                    rows.append(dict(target=target,profile=profile,case=folder.name,sha256=data['sha256'],
                                     flash=data['flashBytes'],ram=data['staticRamBytes'],values=values,
                                     reads=reads,contractSha256=report['contractSha256']))
    (WORK/'verified.json').write_bytes((json.dumps(rows,indent=2)+'\n').encode())
    print('Verified',len(rows),'model runs')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
