"""Compare in-range Char access and trace out-of-range checks on emitted ARM."""
import json
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M4, UC_CPU_ARM_CORTEX_M7)

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_f767_goz_uart import read_symbols
from run_record_strings import native_values


WORK = apc.ROOT / 'build/bounded-indexed-char-equality'
NAME = 'BoundedIndexedCharProbe'
MARKER = 0x600D00BF
SOURCE = f"""program {NAME};
var TextData:string[8]; Index:Byte;
    Results:array[0..24] of DWord;

function CompareLetter(Offset:Byte; var Payload:string[8]):Boolean;
begin Result:=Payload[Offset+1]='A'; end;

function CompareZero(Offset:Byte; var Payload:string[8]):Boolean;
begin Result:=Payload[Offset+1]=#0; end;

begin
  TextData:='AAAAAAAA';
  for Index:=0 to 7 do begin
    if CompareLetter(Index,TextData) then Results[3*Index]:=1;
    if CompareZero(Index,TextData) then Results[3*Index+1]:=1;
    if (TextData[Index+1]='A') then Results[3*Index+2]:=1;
  end;
  Results[24]:={MARKER};
  while true do;
end.
"""
# In-range nonzero characters and the terminator are independent comparisons.
EXPECTED = [value for index in range(8) for value in (int(index<7),int(index==7),int(index<7))]


def trace(out, target):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4 if target.cpu=='cortex-m4' else UC_CPU_ARM_CORTEX_M7)
    for address,size in ((target.flash_base,target.flash_bytes),(target.ram_base,target.ram_bytes)):
        cpu.mem_map(address,size)
    image = (out / (NAME + '.bin')).read_bytes()
    cpu.mem_write(target.flash_base,image)
    stack, = struct.unpack_from('<I',image)
    symbols = read_symbols(out / (NAME + '.symbols.txt'))
    entry, = (value for name,value in symbols.items() if '_$$_COMPARELETTER$' in name)
    stop = target.flash_base + target.flash_bytes - 4
    storage = target.ram_base + 0x2000
    cpu.mem_write(storage,b'AAAAAAAA\0'+b'A'*260)
    reads = []

    def memory(_cpu,_access,address,width,_value,_context):
        reads.append((address-storage,width))

    cpu.hook_add(UC_HOOK_MEM_READ,memory,begin=storage,end=storage+268)
    for offset in range(256):
        reads.clear()
        cpu.reg_write(UC_ARM_REG_R0,offset)
        cpu.reg_write(UC_ARM_REG_R1,storage)
        cpu.reg_write(UC_ARM_REG_SP,stack)
        cpu.reg_write(UC_ARM_REG_LR,stop|1)
        cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
        cpu.emu_start(entry|1,stop,count=1000)
        assert cpu.reg_read(UC_ARM_REG_PC)==stop
        assert bool(cpu.reg_read(UC_ARM_REG_R0))==(offset<7), (offset,reads)
        wanted = [(offset+1,1)] if offset<8 else []
        assert reads==wanted,(offset,reads)


def main():
    WORK.mkdir(parents=True,exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    native.WORK = WORK / 'native'
    native_target = get_target('STM32H743VI')
    compiler = native.prepare_native(native_target)
    native_out, legacy = native.build_native(
        compiler,native_target,source,[],options=('-SSA','-O11111114'),
    )
    native_result = native_values(native_out,legacy,native_target,compiler,NAME,len(EXPECTED),MARKER)
    assert native_result==EXPECTED,(native_result,EXPECTED)
    images = []
    for name in ('STM32H743VI','STM32H723ZG','STM32F401RC'):
        target = get_target(name)
        for profile in ('debug','release'):
            out = WORK/name/profile
            built = apc.build(source,[],out,profile,target=name)
            values,_ = execute_target(out,NAME,len(EXPECTED),MARKER,target)
            assert values==native_result,(name,profile,values)
            trace(out,target)
            images.append({'target':name,'profile':profile,'sha256':built['sha256']})
            print(name,profile,len(values),'matches and 256 address checks passed',flush=True)
    (WORK/'results.json').write_text(json.dumps({
        'values':EXPECTED,'nativeSha256':legacy['sha256'],'images':images,
        'offsetsPerImage':256,'outOfBoundsReadChecksPerImage':248,
    },indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
