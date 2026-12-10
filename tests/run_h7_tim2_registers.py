"""Check TIM2 on the emitted STM32H743VI ARM instructions."""

import json
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.h7_timer_registers import LIBRARY, KEEP_OTHER_FLAGS
from compat.targets import get_target
from run_f767_goz_uart import read_symbols


WORK = apc.ROOT / 'build/h7-tim2-registers'
NAME = 'H7TIM2RegisterProbe'
TARGET = get_target('STM32H743VI')
CLOCK = 0x580244E8
BASE = 0x40000000
MARKER = 0x600D00CB
SOURCE = f"""program {NAME};
var Results:array[0..1] of DWord;
begin
  RCC_APB1LENR.TIM2EN := 1;
  CEN_TIM2_CR1_bit := 0;
  TIM2_PSC := 199;
  TIM2_ARR := 9999;
  TIM2_DIER.UIE := 1;
  ARPE_TIM2_CR1_bit := 1;
  CEN_TIM2_CR1_bit := 1;
  if UIF_TIM2_SR_bit then UIF_TIM2_SR_bit := 0;
  Results[0] := TIM2_CNT;
  Results[1] := {MARKER};
  while true do;
end.
"""


def verify(out,flag):
    symbols = read_symbols(out / (NAME + '.symbols.txt'))
    result, = (value for name,value in symbols.items() if name.endswith('_$$_RESULTS'))
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address,size in ((TARGET.flash_base,TARGET.flash_bytes),(TARGET.ram_base,TARGET.ram_bytes),
                         (BASE,0x1000),(CLOCK & ~0xFFF,0x1000),(0xE000E000,0x2000)):
        cpu.mem_map(address,size)
    for address,value in ((CLOCK,0x200),(BASE,0x11),(BASE+0x0C,4),(BASE+0x10,0x20|flag),(BASE+0x24,789)):
        cpu.mem_write(address,struct.pack('<I',value))
    blob = (out / (NAME + '.bin')).read_bytes()
    cpu.mem_write(TARGET.flash_base,blob)
    stack, reset = struct.unpack_from('<II',blob)
    cpu.reg_write(UC_ARM_REG_SP,stack)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    reads, writes, done = [],[],[]

    def observe(machine,operation,address,width,value,_):
        if address==CLOCK or BASE<=address<BASE+0x1000:
            assert width==4
            if operation==UC_MEM_READ:
                reads.append(address)
            else:
                writes.append((address,value))
        if address==result+4 and value==MARKER:
            done.append(value)
            machine.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,observe)
    cpu.emu_start(reset,0,count=400000)
    assert done==[MARKER], (hex(cpu.reg_read(UC_ARM_REG_PC)), reads, writes)
    assert struct.unpack('<I',cpu.mem_read(result,4))[0]==789
    assert reads==[CLOCK,CLOCK,BASE,BASE+0xC,BASE,BASE,BASE+0x10,BASE+0x24],reads
    expected=[(CLOCK,0x201),(BASE,0x10),(BASE+0x28,199),(BASE+0x2C,9999),
              (BASE+0x0C,5),(BASE,0x90),(BASE,0x91)]
    if flag:
        expected.append((BASE+0x10,KEEP_OTHER_FLAGS))
    assert writes==expected,writes
    return {'reads':reads,'writes':writes}


def main():
    WORK.mkdir(parents=True,exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    results = {}
    for profile in ('debug','release'):
        out = WORK / profile
        build = apc.build(source,[],out,profile,target=TARGET.name,libraries=(LIBRARY,))
        results[profile] = {'sha256':build['sha256'],'cases':[verify(out,flag) for flag in (0,1)]}
        print(profile,'TIM2 volatile access, clock readback and status clear verified')
    (WORK / 'results.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
