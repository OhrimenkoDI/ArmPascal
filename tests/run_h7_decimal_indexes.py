"""Check StrToFloat and constant string indices in generated ARM code."""

import json
import random
import struct

from unicorn import UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_C1_C0_2, UC_ARM_REG_R0

import apc
from compat.targets import get_target
from run_f767_goz_uart import read_symbols
from run_h7_var_string_expressions import FLASH, call, machine


NAME='DecimalIndexProbe'
WORK=apc.ROOT/'build/h7-decimal-indexes'
SOURCE='''program DecimalIndexProbe;
const Prefix = 8;
var Line: string[40];

function Parse(var Text: string[40]): DWord;
var Value: Real;
begin
  Value:=StrToFloat(Text);
  Result:=System.PLongWord(@Value)^;
end;

function Separator(var Text: string[40]): Boolean;
begin
  Result:=False;
  if (Text[Prefix+2] <= ' ') and (' ' <= Text[Prefix+2]) then Result:=True;
end;

begin
  System.PLongWord($24001200)^:=Parse(Line);
  if Separator(Line) then System.PByte($24001204)^:=32;
  while true do;
end.
'''


def f32(value):
    return struct.unpack('<f',struct.pack('<f',value))[0]


def expected(text):
    negative=text.startswith('-')
    unsigned=text[1:] if text.startswith(('+','-')) else text
    if not unsigned or unsigned=='.' or unsigned.count('.')>1 or any(c not in '.0123456789' for c in unsigned):
        return 0
    before,_,after=unsigned.partition('.')
    if len(before)>9 or len(after)>9:
        return 0
    value=0.0
    for i,digit in enumerate(before):
        value=f32(value+f32(int(digit)*10**(len(before)-i-1)))
    for i,digit in enumerate(after,1):
        value=f32(value+f32(int(digit)/10**i))
    if negative:
        value=-value
    return struct.unpack('<I',struct.pack('<f',value))[0]


def observe(out,target,cases):
    cpu=machine(target.flash_bytes,target.ram_base,target.ram_bytes)
    cpu.mem_write(0xE000ED88,struct.pack('<I',0xf00000))
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xf00000)
    image=(out/(NAME+'.bin')).read_bytes()
    cpu.mem_write(FLASH,image)
    stack,=struct.unpack_from('<I',image)
    symbols=read_symbols(out/(NAME+'.symbols.txt'))
    parse,=(a for name,a in symbols.items() if '_$$_PARSE$' in name)
    check,=(a for name,a in symbols.items() if '_$$_SEPARATOR$' in name)
    address=target.ram_base+0x1000

    reads=[]
    def hook(_cpu,_access,at,size,_value,_context):
        reads.append((at-address,size))
    cpu.hook_add(UC_HOOK_MEM_READ,hook,begin=address,end=address+63)

    for text in cases:
        data=text.encode('ascii')+b'\0'
        cpu.mem_write(address,data+b'\xA5'*(64-len(data)))
        reads.clear()
        call(cpu,stack,parse,address)
        assert all(0<=index<=len(text) and width==1 for index,width in reads)
        got=cpu.reg_read(UC_ARM_REG_R0)
        assert got==expected(text),(target.name,text,hex(got),hex(expected(text)))

    cpu.mem_write(address,b'7'*64)
    reads.clear()
    call(cpu,stack,parse,address)
    assert cpu.reg_read(UC_ARM_REG_R0)==0
    assert max(index for index,_ in reads)==20

    for value in (0,31,32,33,255):
        cpu.mem_write(address+10,bytes([value]))
        reads.clear()
        assert call(cpu,stack,check,address)==(value==32)
        assert reads and all((index,width)==(10,1) for index,width in reads)


def main():
    cases=['','-','+','.', '-.','.5','-.5','+.5','0','-0','42','-42','+42','42.',
           '0.0','-0.0','1.2.3','1e2','123456789.123456789',
           '-123456789.123456789','1234567890','0.1234567890','1 2']
    rng=random.Random(743)
    cases.extend(f'{rng.randrange(-999999999,999999999)}.{rng.randrange(1000000000):09d}' for _ in range(90))
    WORK.mkdir(parents=True,exist_ok=True)
    source=WORK/(NAME+'.mpas')
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    results={}
    for name in ('STM32H743VI','STM32H723ZG'):
        for profile in ('debug','release'):
            out=WORK/name/profile
            result=apc.build(source,[],out,profile,target=name)
            observe(out,get_target(name),cases)
            results[name+'/'+profile]={'decimalCases':len(cases)+1,'separatorCases':5,'sha256':result['sha256']}
            print(name,profile,len(cases)+1,'decimal results and five separators match',flush=True)
    (WORK/'results.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
