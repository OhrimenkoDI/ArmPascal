"""Compare binary64 formatting on soft-double and double-FPU STM32 targets."""

import json
import math
import random
import re
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (
    UC_ARM_REG_C1_C0_2, UC_ARM_REG_D0, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
    UC_CPU_ARM_CORTEX_A15, UC_CPU_ARM_CORTEX_M4,
)

import apc
from compat.corpus import sha
from compat.targets import get_target
from run_f767_goz_uart import read_symbols
from run_h7_var_string_expressions import FLASH, OLD_RAM, STOP, call, machine


WORK = apc.ROOT / 'build/extended-format'
NAME = 'ExtendedFormatProbe'
LISTING = apc.ROOT / 'legacy-snapshots/listings-20261207/RoketPas/RoketPas.lst'
DIGEST = 'd67465c62a068c523e99286c8f271e8bc7cfd03821703ae7b8695a110982adf4'
REFERENCE = 0x08014AD8
FORMAT = '''program ExtendedFormatProbe;
type TRegisters = record
  Input: Extended;
  Buffer: array[23] of Char;
end;
var Registers: TRegisters;

procedure FormatValue(var Input: Extended; var Output: string[23]);
begin
  ExtendedToStr(Input, Output);
end;

begin
  FormatValue(Registers.Input, Registers.Buffer);
  while true do;
end.
'''
CASES = (
    (0.0, '0'), (-0.0, '0'), (1.0, '1'), (-1.0, '-1'),
    (0.1, '1e-1'), (0.01, '1e-2'), (0.5, '5e-1'),
    (0.9999999999999999, '9.999999999999998e-1'),
    (1.0000000000000002, '1'), (2.0, '2'),
    (12.34, '12.33999999999999'), (-12.34, '-12.33999999999999'),
    (48.8566, '48.8566'), (1e-6, '1e-6'), (1e-9, '1e-9'),
    (1e6, '1000000'), (1e7, '1e7'), (1e16, '1e16'),
    (1e100, '1.000000000000005e100'), (1e300, '1.000000000000015e300'),
    (math.inf, 'INF'),
)
DIFFERENCES = ((1e99, '1.000000000000005e99'), (-math.inf, '-INF'),
               (math.nan, 'NaN'), (5e-324, '4.940656458412465e-324'))


def raw(value):
    return struct.unpack('<Q', struct.pack('<d',value))[0]


def archived_image():
    assert sha(LISTING)==DIGEST
    rows=re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)',
                    LISTING.read_text(encoding='cp1251'),re.M)
    rom=bytearray(0x200000)
    for address,opcode,operand in rows:
        offset=int(address,16)-FLASH
        if not 0<=offset<len(rom)-4 or len(opcode) not in (4,8):
            continue
        if re.fullmatch(r'#-?\d+',operand):
            data=struct.pack('<I',int(operand[1:])&0xffffffff)
        else:
            data=b''.join(struct.pack('<H',int(opcode[i:i+4],16)) for i in range(0,len(opcode),4))
        rom[offset:offset+len(data)]=data
    return bytes(rom)


def setup_fpu(cpu):
    cpu.mem_write(0xE000ED88,struct.pack('<I',0xf00000))
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xf00000)


def output(cpu, address, *, archived=False):
    data=bytes(cpu.mem_read(address-1,26))
    size=data.index(0)-1
    assert data[0]==data[-1]==0xa5, data
    if not archived:
        assert data[size+2:]==b'\xa5'*(24-size), data
    return data[1:size+1].decode('ascii')


def archived_formats(values):
    cpu=machine(0x200000,OLD_RAM,0x80000)
    cpu.mem_write(FLASH,archived_image())
    setup_fpu(cpu)
    result=[]
    address=OLD_RAM+0x1000
    for value in values:
        cpu.mem_write(address-1,b'\xa5'*26)
        cpu.reg_write(UC_ARM_REG_D0,raw(value))
        call(cpu,OLD_RAM+0x70000,REFERENCE,address)
        result.append(output(cpu,address,archived=True))
    return result


def observe(out,target,expected):
    # Unicorn's M7 model rejects VCMPE.F64. Execute H7's hardware
    # instructions on its VFPv4 model and F401's software path on M4.
    hardware_double=target.name!='STM32F401CC'
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB if hardware_double else UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A15 if hardware_double else UC_CPU_ARM_CORTEX_M4)
    for address,size in ((FLASH,max(target.flash_bytes,0x100000)),(target.ram_base,target.ram_bytes),
                         (0xE000E000,0x2000)):
        cpu.mem_map(address,size)
    image=(out/(NAME+'.bin')).read_bytes()
    cpu.mem_write(FLASH,image)
    setup_fpu(cpu)
    stack,=struct.unpack_from('<I',image)
    symbols=read_symbols(out/(NAME+'.symbols.txt'))
    entry,=(address for name,address in symbols.items() if '_$$_FORMATVALUE$' in name)
    disasm=(out/(NAME+'.disasm.txt')).read_text(encoding='ascii')
    assert ('vmul.f64' in disasm)==hardware_double
    if hardware_double:
        cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    value_address=target.ram_base+0x1000
    text_address=value_address+0x100
    for value,formatted in expected:
        cpu.mem_write(value_address,struct.pack('<d',value))
        cpu.mem_write(text_address-1,b'\xa5'*26)
        call(cpu,stack,entry,value_address,text_address,limit=1_000_000)
        actual=output(cpu,text_address)
        assert actual==formatted,(target.name,value,actual,formatted)
    cpu.reg_write(UC_ARM_REG_FPSCR,0x01000000)
    cpu.mem_write(value_address,struct.pack('<d',5e-324))
    cpu.mem_write(text_address-1,b'\xa5'*26)
    call(cpu,stack,entry,value_address,text_address,limit=1_000_000)
    assert output(cpu,text_address)==DIFFERENCES[-1][1]


def main():
    stable=[value for value,_ in CASES]
    assert archived_formats(stable)==[expected for _,expected in CASES]
    assert archived_formats([1e99,-math.inf])==['1.000000000000005e9','INF']
    rng=random.Random(743)
    gps=[struct.unpack('<f',struct.pack('<f',rng.uniform(-180,180)))[0] for _ in range(128)]
    expected=[*CASES,*DIFFERENCES,*zip(gps,archived_formats(gps))]
    WORK.mkdir(parents=True,exist_ok=True)
    source=WORK/(NAME+'.mpas')
    source.write_bytes(FORMAT.replace('\n','\r\n').encode('ascii'))
    results={}
    for name in ('STM32H743VI','STM32H723ZG','STM32F401CC'):
        for profile in ('debug','release'):
            out=WORK/name/profile
            result=apc.build(source,[],out,profile,target=name)
            observe(out,get_target(name),expected)
            results[name+'/'+profile]={'cases':len(expected)+1,'sha256':result['sha256']}
            print(name,profile,len(expected)+1,'binary64 formats pass',flush=True)
    (WORK/'results.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
