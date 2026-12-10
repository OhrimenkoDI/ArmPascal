"""Verify H7 millisecond delays against a modeled Cortex-M7 counter."""

import json
import struct

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

import apc
from compat.targets import get_target
from run_f767_delay import TRACE, CTRL, COUNT, DEMCR, initialisation, read, wait
from run_f767_goz_window_legacy_math import write as write_source
from run_goz_f401_full import adxl
from run_h7_clock_tree import RCC, ALL, CFG, SEL, DIV, D1


WORK = apc.ROOT / 'build/h7-delay'
NAME = 'DelayH7Probe'
SOURCE = """program DelayH7Probe;
begin
  Delay_ms(0);
  while true do;
end.
"""
ON = [read(DEMCR, TRACE), read(CTRL, 1)]


def wait_trace(chunks, core_hz, start=0xFFFE0000):
    events = []
    for period in chunks:
        cycles = (core_hz*period+999)//1000
        events.extend(wait(start, cycles))
        start += cycles+15
    return events


def cases():
    pll = {CFG:3<<3, SEL:0x52, DIV:0x0101004F, D1:8}
    hse_div = {CFG:2<<3, D1:0x908}
    return (
        ('zero', 0, {CFG:7<<3}, [], False),
        ('pll400-ahb200', 2, pll, initialisation(3)+wait_trace((2,),400_000_000), False),
        ('pll400-long', 1001, pll, ON+wait_trace((1000,1),400_000_000), False),
        ('hse-div-core6m25-ahb3m125', 50, hse_div, ON+wait_trace((50,),6_250_000), False),
        ('hsi64', 1, {}, initialisation(0)+wait_trace((1,),64_000_000), False),
        ('invalid-clock', 1, {CFG:7<<3}, [], True),
        ('no-counter', 1, pll, [read(DEMCR,TRACE),read(CTRL,0x02000000)], True),
        ('locked-counter', 1, pll, initialisation(3,demcr=TRACE)[:-1]+[read(CTRL,0x1000)], True),
        ('stalled-counter', 1, pll, ON+[read(COUNT,100)]*33, True),
    )


def verify(out, target):
    image = (out/(NAME+'.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0],16)
               for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    main, halt = symbols['PASCALMAIN'], symbols['_haltproc']
    routine = symbols['MIKRODELAYF767_$$_DELAY_MS$LONGWORD']
    barrier = symbols['MIKRODELAYF767_$$_COMPLETEDWTENABLE']
    cpu, _ = adxl.prepare_image(image, target, flash_base=target.flash_base, stop_before=main)
    stack = cpu.reg_read(UC_ARM_REG_SP)
    cpu.hook_add(UC_HOOK_CODE, lambda uc,_a,_s,_u: uc.emu_stop(), begin=halt, end=halt)
    observed = {}
    for case, millis, registers, expected, is_halt in cases():
        for offset in ALL:
            cpu.mem_write(RCC+offset,struct.pack('<I',registers.get(offset,0)))
        trace, rcc = [], []

        def push(event):
            i = len(trace)
            assert i<len(expected) and event==expected[i], (case,i,event,expected[i:i+1])
            trace.append(event)

        def dwt(uc, access, addr, width, value, _user):
            if access==UC_MEM_READ:
                row = expected[len(trace):len(trace)+1]
                assert row and row[0][:3]==('read',addr,width), (case,len(trace),addr,row)
                value = row[0][3]
                uc.mem_write(addr,struct.pack('<I',value))
                push(('read',addr,width,value))
            else:
                push(('write',addr,width,value))

        def rcc_bus(_uc, access, addr, width, _value, _user):
            assert access==UC_MEM_READ and width==4 and addr-RCC in ALL
            rcc.append(addr)

        def instruction(uc, pc, width, _user):
            assert width==4 and bytes(uc.mem_read(pc,4))==bytes.fromhex('bff34f8f')
            push(('dsb',))

        handles = [
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, dwt, begin=0xE0001000,end=0xE0001FFF),
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, dwt, begin=DEMCR,end=DEMCR+3),
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, rcc_bus, begin=RCC,end=RCC+0x34),
            cpu.hook_add(UC_HOOK_CODE, instruction, begin=barrier,end=barrier),
        ]
        cpu.reg_write(UC_ARM_REG_R0,millis)
        cpu.reg_write(UC_ARM_REG_SP,stack)
        cpu.reg_write(UC_ARM_REG_LR,main|1)
        cpu.emu_start(routine|1,0,count=20000)
        for handle in handles:
            cpu.hook_del(handle)
        assert cpu.reg_read(UC_ARM_REG_PC)==(halt if is_halt else main), case
        assert trace==expected and bool(rcc)==bool(millis), (case,trace,expected,rcc)
        observed[case] = {'rccReads':rcc,'dwt':trace,'halt':is_halt}
    return observed


def main():
    source = write_source(WORK / (NAME+'.mpas'), SOURCE)
    report = {}
    for part in ('STM32H743VI','STM32H723ZG'):
        target = get_target(part)
        report[part] = {}
        for profile in ('debug','release'):
            out = WORK / part / profile
            built = apc.build(source,[],out,profile,target=part,libraries=['delay-hse25-h7'])
            rows = verify(out,target)
            report[part][profile] = {'cases':rows,'binSha256':built['sha256']}
            print(part, profile, len(rows), 'verified DWT delay cases', flush=True)
    (WORK/'machine.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
