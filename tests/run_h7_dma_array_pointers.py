"""Check a typed DMA array view and byte reads in a consuming unit."""

import json
import struct

from unicorn import UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_XPSR

import apc
from compat.frontend import CompatibilityError, translate
from compat.targets import get_target
from run_f767_goz_uart import read_symbols
from run_h7_var_string_expressions import FLASH, OLD_RAM, call, listing_code, machine


NAME='DmaArrayPointerProbe'
WORK=apc.ROOT/'build/h7-dma-array-pointers'
RX, TX=0x30005000,0x30005800
INDICES=(0,1,1023,2047)
DIGEST='06d5d3337a903b0c766386c20c22446910b9cc67a41baa122748ccb8e70b3779'

PROGRAM='''program DmaArrayPointerProbe;
uses uRingProvider;

function ReadRing(Index: Word): Byte;
begin Result := Ring^[Index]; end;

begin
  BindRing;
  System.PByte($24001200)^ := ReadRing(0);
  ClearRing;
  while true do;
end.
'''

UNIT='''unit uRingProvider;
const Width = 2048;
      RxAddress = 0x30005000;
      TxAddress = 0x30005800;
var Ring: ^array[Width] of Byte;
    Tx: ^Byte;
    StorageLocal: array[Width] of Byte;
procedure BindRing;
procedure ClearRing;
implementation
procedure BindRing;
begin
  @BIND@
end;
procedure ClearRing;
begin
  @CLEAR@
end;
end.
'''


def put(cpu,address,value):
    cpu.mem_write(address,struct.pack('<I',value))


def archived():
    cpu=machine(0x200000,OLD_RAM,0x80000)
    cpu.mem_map(0x30005000,0x1000)
    for start,stop in ((0x0800E4AE,0x0800E4B4),(0x0800DAC0,0x0800DAC8)):
        cpu.mem_write(start,listing_code('RFGrountH743',DIGEST,start,stop))
    pointer=0x20001BF0
    put(cpu,0x0800E70C,RX)
    put(cpu,0x0800E710,pointer)
    put(cpu,0x0800DB48,pointer)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    cpu.emu_start(0x0800E4AF,0x0800E4B4,count=12)
    assert cpu.reg_read(UC_ARM_REG_PC)==0x0800E4B4
    assert bytes(cpu.mem_read(pointer,4))==struct.pack('<I',RX)
    expected=[]
    for row,index in enumerate(INDICES):
        value=0x29+row
        cpu.mem_write(RX+index,bytes([value]))
        cpu.reg_write(UC_ARM_REG_R4,index)
        cpu.emu_start(0x0800DAC1,0x0800DAC8,count=12)
        assert cpu.reg_read(UC_ARM_REG_PC)==0x0800DAC8 and cpu.reg_read(UC_ARM_REG_R5)==value
        expected.append(value)
    return expected


def observe(out,target,expected):
    cpu=machine(target.flash_bytes,target.ram_base,target.ram_bytes)
    cpu.mem_map(0x30005000,0x1000)
    image=(out/(NAME+'.bin')).read_bytes()
    cpu.mem_write(FLASH,image)
    stack,=struct.unpack_from('<I',image)
    symbols=read_symbols(out/(NAME+'.symbols.txt'))
    def symbol(part):
        value,=(address for name,address in symbols.items() if part in name)
        return value

    pointer=symbol('_$$_RING')
    transmit=symbol('_$$_TX')
    bind=symbol('_$$_BINDRING')
    clear=symbol('_$$_CLEARRING')
    read=symbol('_$$_READRING$')
    d2=target.name=='STM32H743VI'
    receive,send=(RX,TX) if d2 else (symbol('_$$_STORAGELOCAL'),)*2
    call(cpu,stack,bind)
    assert bytes(cpu.mem_read(pointer,4))==struct.pack('<I',receive)
    assert bytes(cpu.mem_read(transmit,4))==struct.pack('<I',send)

    observed=[]
    def hook(_cpu,_access,addr,width,_value,_context):
        observed.append((addr,width))
    cpu.hook_add(UC_HOOK_MEM_READ,hook,begin=receive,end=receive+2047)
    from unicorn.arm_const import UC_ARM_REG_R0
    for index,value in zip(INDICES,expected,strict=True):
        cpu.mem_write(receive+index,bytes([value]))
        call(cpu,stack,read,index)
        assert cpu.reg_read(UC_ARM_REG_R0)==value
    assert observed==[(receive+index,1) for index in INDICES]
    call(cpu,stack,clear)
    assert bytes(cpu.mem_read(pointer,4))==bytes(cpu.mem_read(transmit,4))==b'\0'*4
    assert observed==[(receive+index,1) for index in INDICES]


def main():
    expected=archived()
    WORK.mkdir(parents=True,exist_ok=True)
    source,unit=WORK/(NAME+'.mpas'),WORK/'uRingProvider.mpas'
    source.write_bytes(PROGRAM.replace('\n','\r\n').encode('ascii'))
    outside=UNIT.replace('@BIND@','Ring:=0x30047FFF; Tx:=TxAddress;')
    try:
        translate(outside,target='STM32H743VI')
    except CompatibilityError as exc:
        assert exc.code=='MP019' and 'D2 SRAM' in exc.message
    else:
        raise AssertionError('Out-of-range D2 array pointer accepted')
    results={}
    for target in ('STM32H743VI','STM32H723ZG'):
        stm743=target=='STM32H743VI'
        binding='Ring:=RxAddress; Tx:=TxAddress;' if stm743 else 'Ring:=@StorageLocal; Tx:=@StorageLocal[0];'
        clear='Ring:=0; Tx:=0;' if stm743 else 'Ring:=nil; Tx:=nil;'
        unit.write_bytes(UNIT.replace('@BIND@',binding).replace('@CLEAR@',clear).replace('\n','\r\n').encode('ascii'))
        for profile in ('debug','release'):
            out=WORK/target/profile
            result=apc.build(source,[unit],out,profile,target=target)
            observe(out,get_target(target),expected)
            results[target+'/'+profile]={'reads':len(expected),'usesD2Address':stm743,'sha256':result['sha256']}
            print(target,profile,'pointer initialization and four byte reads match',flush=True)
    (WORK/'results.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
