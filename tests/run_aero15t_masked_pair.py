"""Check eager masked comparisons and ordered changes to simulated DTCM words."""

import itertools
import json
import struct

import apc
from run_aero15t_dtcm_profile import PROFILE, TARGET, fixtures, write_fixture
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_XPSR,
                               UC_CPU_ARM_CORTEX_M7)


WORK = apc.ROOT / 'build/aero15t-masked-pair'
NAME = 'AeroMaskedPairProbe'
FLAGS1, FLAGS2, OUTPUT = 0x2000F300, 0x2000F304, 0x2000F018
A, B = 1 << 24, 1 << 25
EXIT = 0x081FFFF0
WORD = struct.Struct('<I')
PROGRAM = '''program AeroMaskedPairProbe;
uses uMainVar,uPerf;
procedure EvaluateGate;
begin
  ProbeGateA := (MainVar.SRL4Pack.SafStatus1 = 0)
                   and (MainVar.SRL4Pack.SafStatus2 and 0x0000FFFF = 0);
  ProbeGateB := ProbeGateA;
  MainVar.SRL4Pack.SafStatus2.25 := not ProbeGateA;
end;
begin
  EvaluateGate;
  while true do;
end.
'''


def observe(binary, entry, first, second, before):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(TARGET.flash_base,TARGET.flash_bytes)
    cpu.mem_map(0x20000000,0x80000)
    cpu.mem_write(TARGET.flash_base,binary)
    for address,value in ((FLAGS1,first),(FLAGS2,second),(OUTPUT,before)):
        cpu.mem_write(address,WORD.pack(value))
    cpu.reg_write(UC_ARM_REG_SP,TARGET.stack_top - 16)
    cpu.reg_write(UC_ARM_REG_LR,EXIT | 1)
    cpu.reg_write(UC_ARM_REG_XPSR,1 << 24)
    events = []

    def memory(machine, operation, address, width, value, _):
        if operation == UC_MEM_READ:
            value = WORD.unpack(machine.mem_read(address,width))[0]
            events.append(('read',address,width,value))
        else:
            events.append(('write',address,width,value))

    for address in (FLAGS1,FLAGS2,OUTPUT):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,memory,begin=address,end=address)
    cpu.emu_start(entry | 1,EXIT,count=2500)
    assert cpu.reg_read(UC_ARM_REG_PC) == EXIT, (hex(cpu.reg_read(UC_ARM_REG_PC)),events)
    enabled = first == 0 and second & 0xFFFF == 0
    out_a = (before & ~A) | (A if enabled else 0)
    out_ab = (out_a & ~B) | (B if enabled else 0)
    flag = (second & ~B) | (0 if enabled else B)
    assert events == [('read',FLAGS1,4,first),('read',FLAGS2,4,second),
                      ('read',OUTPUT,4,before),('write',OUTPUT,4,out_a),
                      ('read',OUTPUT,4,out_a),('read',OUTPUT,4,out_a),('write',OUTPUT,4,out_ab),
                      ('read',OUTPUT,4,out_ab),('read',FLAGS2,4,second),('write',FLAGS2,4,flag)], events


def main():
    _,units,_,_,_ = fixtures()
    source = WORK / 'inputs' / (NAME+'.mpas')
    write_fixture(source,PROGRAM)
    report = {}
    first_words = (0,1,0x80000000,0xFFFFFFFF)
    second_words = (0,1,0x8000,0x10000,0x80000000,0x02000000,0xFFFFFFFF)
    outputs = (0xA155787A & ~(A|B), 0xA155787A | (A|B))
    for profile in ('debug','release'):
        output = WORK / profile
        result = apc.build(source,units,output,profile,target=TARGET.name,dtcm_layout=PROFILE)
        binary = (output/(NAME+'.bin')).read_bytes()
        symbols = {parts[2]: int(parts[0],16) for line in (output/(NAME+'.symbols.txt')).read_text().splitlines()
                   if len(parts := line.split()) == 3}
        entry = symbols[f'P${NAME.upper()}_$$_EVALUATEGATE']
        count = 0
        for first,second,old in itertools.product(first_words,second_words,outputs):
            observe(binary,entry,first,second,old)
            count += 1
        report[profile] = {'flashBytes':result['flashBytes'],'cases':count,'sha256':result['sha256']}
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report)


if __name__ == '__main__':
    main()
