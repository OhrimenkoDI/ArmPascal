"""Check the eager binary32 threshold and RAM bit evaluation on ARM."""

import itertools
import json

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_A7)

import apc
from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
from audit_aero15t_f32_predicate import WORD
from run_aero15t_dtcm_profile import PROFILE, TARGET, fixtures, write_fixture
from run_f767_goz_uart import read_symbols
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-real-gate'
NAME = 'RealGateProbe'
EXIT = 0x081FFFF0
READY, OLD_REAL = 0x2000F000, 0x20006850
START = 0x08005798
BRANCHES = {0x080057C6:1, 0x080058FC:0}
LITERALS = (0x0800588C,0x08005898,0x0800589C)
VALUES = (
    0,0x80000000,1,0x80000001,0x3C23D709,0x3C23D70A,0x3C23D70B,0xBC23D70B,
    0x7F800000,0xFF800000,0x7FC00017,0xFFC00019,0x7F800007,0xFF800003,
)
PROGRAM = '''program RealGateProbe;
uses uMainVar,uPerf;
var Outcome:DWord;
procedure Check;
begin
  if (TestReady) and (MaxSpeed > 0.01) then Outcome := 1 else Outcome := 0;
end;
begin Check; while true do; end.
'''


def prepare():
    _,units,_,_,_ = fixtures()
    program = WORK/'inputs'/(NAME+'.mpas')
    write_fixture(program,PROGRAM)
    additions = {'umainvar':'  MaxSpeed:Real;\n', 'uperf':'  TestReady:sbit at MainStatus.7;\n'}
    inputs = []
    for path in units:
        if path.stem not in additions:
            inputs.append(path)
            continue
        replacement = WORK/'inputs'/path.name
        text = path.read_text(encoding='ascii').replace('implementation',additions[path.stem]+'implementation')
        write_fixture(replacement,text)
        inputs.append(replacement)
    return program,inputs


def observe(binary, entry, speed_address, ready, speed, output=None):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A7)
    cpu.mem_map(TARGET.flash_base,TARGET.flash_bytes)
    cpu.mem_map(0x20000000,0x80000)
    cpu.mem_write(TARGET.flash_base,binary)
    cpu.mem_write(READY,WORD.pack(ready<<7))
    cpu.mem_write(speed_address,WORD.pack(speed))
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    cpu.reg_write(UC_ARM_REG_FPSCR,0)
    cpu.reg_write(UC_ARM_REG_SP,TARGET.stack_top-16)
    cpu.reg_write(UC_ARM_REG_LR,EXIT|1)
    events = []
    branch = []

    def memory(_cpu,_op,address,width,_value,_context):
        if address in (speed_address,READY):
            events.append((address,width))

    def stop(machine,pc,_size,_context):
        if pc in BRANCHES:
            branch.append(BRANCHES[pc])
            machine.emu_stop()

    if output is None:
        cpu.hook_add(UC_HOOK_CODE,stop)
    cpu.hook_add(UC_HOOK_MEM_READ,memory)
    cpu.emu_start(entry|1,EXIT,count=3000)
    assert events == [(speed_address,4),(READY,4)], events
    if output is None:
        result, = branch
    else:
        assert cpu.reg_read(UC_ARM_REG_PC) == EXIT
        result = WORD.unpack(cpu.mem_read(output,4))[0]
    return result,cpu.reg_read(UC_ARM_REG_FPSCR)&0xF800009F


def main():
    source,units = prepare()
    archived = native({'gate':(START,min(BRANCHES),LITERALS)},listing=LISTING,checksum=LISTING_SHA)
    expected = {(ready,speed):observe(archived,START,OLD_REAL,ready,speed)
                for ready,speed in itertools.product((0,1),VALUES)}
    report = {}
    for profile in ('debug','release'):
        out = WORK/profile
        result = apc.build(source,units,out,profile,target=TARGET.name,dtcm_layout=PROFILE)
        image = (out/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(out/(NAME+'.symbols.txt'))
        output, = (value for name,value in symbols.items() if name.endswith('_$$_OUTCOME'))
        entry, = (value for name,value in symbols.items() if name.endswith('_$$_CHECK'))
        speed_address, = (value for name,value in symbols.items() if name.endswith('_$$_MAXSPEED'))
        for (ready,speed),oracle in expected.items():
            assert observe(image,entry,speed_address,ready,speed,output) == oracle, (profile,ready,speed,oracle)
        report[profile] = {'flashBytes':result['flashBytes'], 'sha256':result['sha256'], 'cases':len(expected)}
        print(profile,len(expected),'matching branches, eager reads and FPSCR flags')
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
