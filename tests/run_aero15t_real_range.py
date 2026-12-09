"""Compare the generated Real range updates with the archived predicate oracle."""

import itertools
import json
import math

import apc
from audit_aero15t_f32_predicate import FLAGS, HIGH, LOW, VALUES, WORD, real
from compat.frontend import CompatibilityError
from run_aero15t_dtcm_profile import PROFILE, TARGET, fixtures, write_fixture
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_A7)


WORK = apc.ROOT / 'build/aero15t-real-range'
NAME = 'AeroRealRangeProbe'
INPUTS = (0x2000F400, 0x2000F40C, 0x2000F418, 0x2000F424)
EXIT = 0x081FFFF0


def program():
    paths = []
    calls = []
    for index in range(1,5):
        path = f'CheckPressure{index}'
        calls.append(path+';')
        paths.append(f'''procedure {path};
begin
  MainVar.SRL4Pack.SafStatus1.{10+index} :=
    (MainVar.ArBlockDATA[{index}].Press_RAW < -1.1) or
    (MainVar.ArBlockDATA[{index}].Press_RAW > 50.0);
end;''')
    return '\n'.join([f'program {NAME};','uses uMainVar,uPerf;',*paths,
                      'begin',*calls,'  while true do;','end.',''])


def real_decision(first, second):
    a, b = real(first), real(second)
    return not a >= real(LOW) or b > real(HIGH), math.isnan(a) or math.isnan(b)


def observe(binary, entry, address, mask, first, second, before, decide=real_decision):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A7)
    cpu.mem_map(TARGET.flash_base,TARGET.flash_bytes)
    cpu.mem_map(0x20000000,0x80000)
    cpu.mem_write(TARGET.flash_base,binary)
    cpu.mem_write(address,WORD.pack(first))
    cpu.mem_write(FLAGS,WORD.pack(before))
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1 << 30)
    cpu.reg_write(UC_ARM_REG_FPSCR,0)
    cpu.reg_write(UC_ARM_REG_SP,TARGET.stack_top - 16)
    cpu.reg_write(UC_ARM_REG_LR,EXIT | 1)
    events = []

    def memory(machine, operation, location, width, value, _):
        if operation == UC_MEM_READ:
            if location == address and events:
                machine.mem_write(address,WORD.pack(second))
            value = WORD.unpack(machine.mem_read(location,width))[0]
            events.append(('read',location,width,value))
        else:
            events.append(('write',location,width,value))

    for location in (address,FLAGS):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,memory,begin=location,end=location)
    cpu.emu_start(entry | 1,EXIT,count=300)
    assert cpu.reg_read(UC_ARM_REG_PC) == EXIT
    outside, invalid = decide(first,second)
    after = before & ~mask
    if outside:
        after |= mask
    assert events == [('read',address,4,first),('read',address,4,second),
                      ('read',FLAGS,4,before),('write',FLAGS,4,after)], (events, hex(first), hex(second))
    assert cpu.reg_read(UC_ARM_REG_FPSCR) & 1 == invalid


def main():
    _,units,_,_,_ = fixtures()
    source = WORK / 'inputs' / (NAME+'.mpas')
    write_fixture(source,program())
    report = {}
    for profile in ('debug','release'):
        output = WORK / profile
        result = apc.build(source,units,output,profile,target=TARGET.name,dtcm_layout=PROFILE)
        code = (output/(NAME+'.disasm.txt')).read_text(encoding='ascii')
        start = code.index('<APCRAMBITS_$$_APCREAL32OUTSIDE$LONGWORD$LONGWORD$LONGWORD$$LONGWORD>:')
        body = code[start:].split('\n\n',1)[0]
        assert body.count('vcmpe.f32') == 2 and body.count('vldr') == 2
        binary = (output/(NAME+'.bin')).read_bytes()
        symbols = {parts[2]: int(parts[0],16) for line in (output/(NAME+'.symbols.txt')).read_text().splitlines()
                   if len(parts := line.split()) == 3}
        for index,address in enumerate(INPUTS,1):
            entry = symbols[f'P${NAME.upper()}_$$_CHECKPRESSURE{index}']
            mask = 1 << (10+index)
            for first,second,old in itertools.product(VALUES,VALUES,(0,mask)):
                before = (0xA557D474 & ~mask) | old
                observe(binary,entry,address,mask,first,second,before)
        report[profile] = {'flashBytes':result['flashBytes'],'cases': len(INPUTS)*len(VALUES)**2*2,
                           'sha256':result['sha256']}
    try:
        apc.build(source,units,WORK/'soft','release',target=TARGET.name,dtcm_layout=PROFILE,fpu='soft')
    except CompatibilityError as error:
        assert error.code == 'MP022' and 'requires hardware Real32' in str(error), error
    else:
        raise AssertionError('The hardware predicate was accepted in software mode')
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report)


if __name__ == '__main__':
    main()
