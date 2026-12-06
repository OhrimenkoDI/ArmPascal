"""Execute compiled ARM firmware; peripheral registers are simulated memory."""
from pathlib import Path
import json
import struct
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'tmp/testdeps'))
try:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_WRITE
    from unicorn.arm_const import (UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_XPSR,
                                  UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)
except ImportError:
    raise SystemExit('Install test dependency: python -m pip install unicorn==2.1.4')

out=ROOT/'build'
symbols={parts[2]:int(parts[0],16) for line in (out/'OopBlink.symbols.txt').read_text().splitlines()
         if len(parts:=line.split())==3}
cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0x08000000,0x10000),(0x20000000,0x2000),
                  (0x40021000,0x1000),(0x50000000,0x1000),(0xE000E000,0x2000)]:
    cpu.mem_map(addr,size)
image=(out/'OopBlink.bin').read_bytes()
cpu.mem_write(0x08000000,image)
# Poison RAM: startup must really copy .data and clear .bss.
cpu.mem_write(0x20000000,b'\xa5'*0x2000)
sp,reset=struct.unpack('<II',image[:8])
cpu.reg_write(UC_ARM_REG_SP,sp)
cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
cpu.emu_start(reset,symbols['self_test_done'],count=200000)
assert cpu.reg_read(UC_ARM_REG_PC)==symbols['self_test_done'], 'Startup did not reach test marker'
read=lambda addr:int.from_bytes(cpu.mem_read(addr,4),'little')
assert read(symbols['self_test_result'])==0x600D0300, 'OOP/data/BSS self-test failed'
assert read(0xE000ED08)==0x08000000

def sym(fragment):
    found=[v for k,v in symbols.items() if fragment in k and not k.endswith('$indirect')]
    assert len(found)==1,(fragment,found)
    return found[0]

def call(addr,*args):
    cpu.reg_write(UC_ARM_REG_SP,0x20002000)
    cpu.reg_write(UC_ARM_REG_LR,0x0800FF01)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    for r,v in zip([UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2],args):
        cpu.reg_write(r,v&0xFFFFFFFF)
    cpu.emu_start(addr|1,0x0800FF00,count=100000)
    assert cpu.reg_read(UC_ARM_REG_PC)==0x0800FF00
    assert cpu.reg_read(UC_ARM_REG_SP)==0x20002000

cpu.mem_write(0x50000000,struct.pack('<I',0xEBFFFFFF))
call(sym('STM32G030_$$_BOARDINIT'))
assert read(0x50000000)==((0xEBFFFFFF&~0x300)|0x100), 'PA4/SWD mode changed incorrectly'
assert read(0xE000E014)==15999 and read(0xE000E010)==7
tick=sym('U_$STM32G030_$$_TICKMS')
call(symbols['SysTick_Handler'])
call(symbols['SysTick_Handler'])
assert read(tick)==2
call(sym('STM32G030_$$_MILLIS'))
assert cpu.reg_read(UC_ARM_REG_R0)==2

led=sym('U_$P$OOPBLINK_$$_LED')
start=sym('TBLINKER_$__$$_START')
update=sym('TBLINKER_$__$$_UPDATE')
writes=[]
def observe(uc,access,address,size,value,user):
    if address==0x50000018:
        assert size==4, 'GPIO requires word writes'
        writes.append(value)
cpu.hook_add(UC_HOOK_MEM_WRITE,observe)
call(start,led,500,0)
assert writes==[0x10]
call(update,led,499); assert len(writes)==1
call(update,led,500); assert writes[-1]==0x100000
call(update,led,999); assert len(writes)==2
call(update,led,1000); assert writes[-1]==0x10
call(start,led,500,0xFFFFFF00)
count=len(writes)
call(update,led,(0xFFFFFF00+499)&0xFFFFFFFF); assert len(writes)==count
call(update,led,(0xFFFFFF00+500)&0xFFFFFFFF); assert writes[-1]==0x100000

report=dict(result='passed', engine='Unicorn Cortex-M Thumb',
            cases=['reset_vector_and_startup','initialized_data_copy','bss_zero',
                   'object_constructor','inheritance','virtual_dispatch_via_base_pointer',
                   'GPIO_PA4_and_SWD_preservation','SysTick_handler_body','Millis_volatile_read',
                   'blink_boundaries','millisecond_wrap','32_bit_GPIO_writes'],
            limitations=['No cycle-accurate peripheral model',
                         'SysTick handler invoked as function; exception entry/return not emulated',
                         'Firmware not flashed to hardware'])
(out/'emulator-tests.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
