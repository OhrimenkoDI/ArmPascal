"""Check the registered H7 MMIO addresses, widths and fresh reads."""

import json
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

import apc
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_goz_f401_full import adxl


WORK = apc.ROOT / 'build/h7-clock-registers'
NAME = 'ClockRegistersProbe'
LIBRARY = 'clock-registers-h7'
REGISTERS = (
    ('PWR_CR3', 0x5802480C),
    ('RCC_CR', 0x58024400), ('RCC_CFGR', 0x58024410),
    ('RCC_D1CFGR', 0x58024418), ('RCC_D2CFGR', 0x5802441C), ('RCC_D3CFGR', 0x58024420),
    ('RCC_PLLCKSELR', 0x58024428), ('RCC_PLLCFGR', 0x5802442C), ('RCC_PLL1DIVR', 0x58024430),
    ('RCC_PLL2DIVR', 0x58024438), ('RCC_PLL2FRACR', 0x5802443C),
    ('RCC_PLL3DIVR', 0x58024440), ('RCC_PLL3FRACR', 0x58024444),
    ('RCC_D1CCIPR', 0x5802444C), ('RCC_D2CCIP2R', 0x58024454), ('RCC_APB1LRSTR', 0x58024490),
    ('RCC_AHB1ENR', 0x580244D8), ('RCC_AHB2ENR', 0x580244DC), ('RCC_AHB4ENR', 0x580244E0),
    ('RCC_APB1LENR', 0x580244E8),
    ('GPIOA_MODER', 0x58020000), ('GPIOA_OTYPER', 0x58020004),
    ('GPIOA_OSPEEDR', 0x58020008), ('GPIOA_PUPDR', 0x5802000C),
    ('GPIOA_AFRL', 0x58020020), ('GPIOA_AFRH', 0x58020024),
    ('GPIOE_MODER', 0x58021000), ('GPIOE_OTYPER', 0x58021004),
    ('GPIOE_OSPEEDR', 0x58021008), ('GPIOE_PUPDR', 0x5802100C), ('GPIOE_AFRH', 0x58021024),
)
PORT_J_ODR, PORT_H_IDR = 0x58022414, 0x58021C10
PORT_A_IDR, PORT_E_IDR = 0x58020010, 0x58021010


def source():
    statements = [f"  {name} := ${i+1:X};\n  Results[{2*i}] := {name};\n  Results[{2*i+1}] := {name};"
                  for i, (name, _) in enumerate(REGISTERS)]
    return (f"program {NAME};\n"
            f"var Results: array[0..{2*len(REGISTERS)+2}] of DWord;\n"
            "    OutputBit: sbit at GPIOJ_ODR.2;\n"
            "    InputBit: sbit at GPIOH_IDR.3;\n"
            "procedure RunProbe;\nbegin\n" + "\n".join(statements) + "\n"
            "  OutputBit := 1;\n"
            f"  Results[{2*len(REGISTERS)}] := InputBit;\n"
            f"  Results[{2*len(REGISTERS)+1}] := GPIOA_IDR - GPIOA_IDR;\n"
            f"  Results[{2*len(REGISTERS)+2}] := GPIOE_IDR;\n"
            "end;\nbegin RunProbe; while true do; end.\n")


def verify(out, target):
    image = (out/(NAME+'.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0],16)
               for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    main = symbols['PASCALMAIN']
    run, = (value for key,value in symbols.items() if key.endswith('_$$_RUNPROBE'))
    result, = (value for key,value in symbols.items() if key.endswith('_$$_RESULTS'))
    cpu, _ = adxl.prepare_image(image, target, flash_base=target.flash_base, stop_before=main)
    events = []
    calls = {}
    expected = []
    expected_results = []
    for i, (_, addr) in enumerate(REGISTERS):
        first, second = 0x10000+i, 0x20000+i
        calls[addr] = iter((first, second))
        expected.extend((('write', addr, 4, i+1), ('read', addr, 4, first), ('read', addr, 4, second)))
        expected_results.extend((first, second))
    calls[PORT_J_ODR] = iter((0x80,))
    calls[PORT_H_IDR] = iter((8,))
    expected.extend((('read',PORT_J_ODR,4,0x80),('write',PORT_J_ODR,4,0x84),('read',PORT_H_IDR,4,8)))
    calls[PORT_A_IDR] = iter((0x1234,0x1200))
    calls[PORT_E_IDR] = iter((0xABCD,))
    expected.extend((('read',PORT_A_IDR,4,0x1234),('read',PORT_A_IDR,4,0x1200),('read',PORT_E_IDR,4,0xABCD)))
    expected_results.extend((1,0x34,0xABCD))

    def bus(uc, access, addr, width, value, _user):
        was_read = access == UC_MEM_READ
        if was_read:
            value = next(calls[addr])
            uc.mem_write(addr, struct.pack('<I', value))
        events.append(('read' if was_read else 'write',addr,width,value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,bus,begin=0x58020000,end=0x58024BFF)
    cpu.reg_write(UC_ARM_REG_LR,main|1)
    cpu.emu_start(run|1,0,count=20000)
    assert cpu.reg_read(UC_ARM_REG_PC) == main
    assert events == expected, (target.name, events, expected)
    values = list(struct.unpack(f'<{len(expected_results)}I', cpu.mem_read(result,4*len(expected_results))))
    assert values == expected_results
    return events


def main():
    program = write(WORK / (NAME+'.mpas'), source())
    report = {}
    for part in ('STM32H743VI','STM32H723ZG'):
        target = get_target(part)
        report[part] = {}
        for profile in ('debug','release'):
            out = WORK / part / profile
            built = apc.build(program,[],out,profile,target=part,libraries=[LIBRARY])
            events = verify(out,target)
            report[part][profile] = {'events':events, 'binSha256':built['sha256']}
            print(part, profile, len(events), 'verified MMIO events', flush=True)
    (WORK/'machine.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
