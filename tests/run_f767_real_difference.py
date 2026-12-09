"""Compare four generated binary32 difference predicates against archived Thumb."""

import itertools
import json

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_A7)

import apc
from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
from audit_aero15t_f32_predicate import WORD
from compat.frontend import CompatibilityError
from run_aero15t_dtcm_profile import PROFILE, TARGET, fixtures, write_fixture
from run_f767_goz_uart import read_symbols
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-real-difference'
NAME = 'RealDifferenceProbe'
EXIT = 0x081FFFF0
OUTPUT = 0x2000F304
CASES = (
    (0x08005630,0x08005664,0x2000F128,0x2000F120,0x08005868),
    (0x08005664,0x08005698,0x2000F1AC,0x2000F1A4,0x08005874),
    (0x08005698,0x080056CC,0x2000F230,0x2000F228,0x0800587C),
    (0x080056CC,0x08005700,0x2000F2B4,0x2000F2AC,0x08005884),
)
VALUES = (
    0,0x80000000,1,0x80000001,0x40A00000,0x409FFFFF,0x40A00001,0xC0A00000,
    0xC0A00001,0x7F800000,0xFF800000,0x7FC00013,0x7F800007,
)
ABS_UNIT = '''unit uLibProc;
function AbsR(vin:Real):Real;
implementation
function AbsR(vin:Real):Real;
begin
  if vin>=0.0 then Result:=vin else Result:=-vin;
end;
end.
'''


def source():
    statements = [f'''procedure Check{index};
begin
 MainVar.SRL4Pack.SafStatus2.{15+index} :=
   (5.0 < AbsR(MainVar.SRL4Pack.TelPackage[{index}].RotAngTarget -
               MainVar.SRL4Pack.TelPackage[{index}].RotAngActual));
end;''' for index in range(1,5)]
    return '\n'.join([f'program {NAME};','uses uMainVar,uLibProc;',*statements,
                      'begin Check1; Check2; Check3; Check4; while true do; end.',''])


def observe(binary, entry, stop, actual_address, target_address, actual, target, previous):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A7)
    cpu.mem_map(TARGET.flash_base,TARGET.flash_bytes)
    cpu.mem_map(0x20000000,0x80000)
    cpu.mem_write(TARGET.flash_base,binary)
    for address,value in ((actual_address,actual),(target_address,target),(OUTPUT,previous)):
        cpu.mem_write(address,WORD.pack(value))
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    cpu.reg_write(UC_ARM_REG_FPSCR,0)
    cpu.reg_write(UC_ARM_REG_SP,TARGET.stack_top-16)
    cpu.reg_write(UC_ARM_REG_LR,EXIT|1)
    events = []

    def memory(machine,operation,address,width,value,_):
        if operation == UC_MEM_READ:
            value = WORD.unpack(machine.mem_read(address,width))[0]
            events.append(('read',address,width,value))
        else:
            events.append(('write',address,width,value))

    for address in (actual_address,target_address,OUTPUT):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,memory,begin=address,end=address)
    cpu.emu_start(entry|1,stop,count=500)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop
    assert [event[:3] for event in events] == [
        ('read',actual_address,4),('read',target_address,4),
        ('read',OUTPUT,4),('write',OUTPUT,4),
    ], events
    return events[-1][3], cpu.reg_read(UC_ARM_REG_FPSCR) & 0xF800009F


def main():
    _,units,_,_,_ = fixtures()
    program = WORK/'inputs'/(NAME+'.mpas')
    helper = WORK/'inputs/uLibProc.mpas'
    write_fixture(program,source())
    write_fixture(helper,ABS_UNIT)
    units.append(helper)
    blocks = {str(i):(start,stop,(literal,literal+4,0x08005870))
              for i,(start,stop,_a,_t,literal) in enumerate(CASES)}
    blocks['absr'] = (0x08001348,0x0800136A,())
    archived = native(blocks,listing=LISTING,checksum=LISTING_SHA)
    expected = []
    for index,(start,stop,actual_address,target_address,_literal) in enumerate(CASES,1):
        bit = 1 << (15+index)
        for actual,target,old in itertools.product(VALUES,VALUES,(0,bit)):
            previous = (0xA55A00C3 & ~bit)|old
            oracle = observe(archived,start,stop,actual_address,target_address,actual,target,previous)
            assert oracle[0] & ~bit == previous & ~bit
            expected.append((index,actual_address,target_address,actual,target,previous,oracle))

    report = {}
    for profile in ('debug','release'):
        out = WORK/profile
        result = apc.build(program,units,out,profile,target=TARGET.name,dtcm_layout=PROFILE)
        image = (out/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(out/(NAME+'.symbols.txt'))
        entries = {index:symbols[f'P${NAME.upper()}_$$_CHECK{index}'] for index in range(1,5)}
        for index,actual_address,target_address,actual,target,previous,oracle in expected:
            assert observe(image,entries[index],EXIT,actual_address,target_address,actual,target,previous) == oracle, (
                profile,index,actual,target,previous,oracle)
        report[profile] = {'flashBytes':result['flashBytes'], 'sha256':result['sha256'], 'cases':len(expected)}
        print(profile,len(expected),'matching bit updates, RAM reads and FPSCR flags')
    try:
        apc.build(program,units,WORK/'soft','release',target=TARGET.name,dtcm_layout=PROFILE,fpu='soft')
    except CompatibilityError as error:
        assert error.code == 'MP022' and 'requires hardware Real32' in str(error), error
    else:
        raise AssertionError('The hardware predicate was accepted in software mode')
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
