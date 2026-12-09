"""Check the read-only H7 clock-tree library with modeled RCC register values."""

import json
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.targets import get_target
from run_f767_goz_uart import read_symbols, store


WORK = apc.ROOT / 'build/h7-clock-tree'
NAME = 'H7ClockTreeProbe'
TARGETS = ('STM32H743VI', 'STM32H723ZG')
RCC = 0x58024400
RESULTS = 0x24003000
SOURCE = '''program H7ClockTreeProbe;
procedure Probe(ExtHz: DWord);
var Tree: TH7ClockTree;
begin
  System.PLongWord($24003000)^ := Ord(APCReadH7Clocks(ExtHz,Tree));
  System.PLongWord($24003004)^ := Tree.SysClkHz;
  System.PLongWord($24003008)^ := Tree.CoreHz;
  System.PLongWord($2400300C)^ := Tree.AhbHz;
  System.PLongWord($24003010)^ := Tree.Apb1Hz;
  System.PLongWord($24003014)^ := Tree.Apb2Hz;
  System.PLongWord($24003018)^ := Tree.Apb3Hz;
  System.PLongWord($2400301C)^ := Tree.Apb4Hz;
end;
begin Probe(0); while true do; end.
'''
CR, CFG, D1, D2, D3, SEL, PLL, DIV, FRAC = (0, 0x10, 0x18, 0x1C, 0x20, 0x28, 0x2C, 0x30, 0x34)
ALL = (CR, CFG, D1, D2, D3, SEL, PLL, DIV, FRAC)
CASES = (
    ('hsi', 0, {}, (64_000_000,) * 7),
    ('hsi-div8', 0, {CR: 3 << 3}, (8_000_000,) * 7),
    ('csi', 0, {CFG: 1 << 3}, (4_000_000,) * 7),
    ('hse', 25_000_000, {CFG: 2 << 3}, (25_000_000,) * 7),
    ('hse-unknown', 0, {CFG: 2 << 3}, ()),
    ('pll-hse', 25_000_000, {CFG: 3 << 3, SEL: 0x52, DIV: 0x0101004F, D1: 0x48, D2: 0x440, D3: 0x40},
     (400_000_000, 400_000_000, 200_000_000, 100_000_000, 100_000_000, 100_000_000, 100_000_000)),
    ('pll-fractional', 25_000_000, {CFG: 3 << 3, SEL: 0x52, PLL: 1, DIV: 79 | (1 << 9), FRAC: 2048 << 3},
     (200_625_000,) * 7),
    ('pll-fraction-disabled', 25_000_000, {CFG: 3 << 3, SEL: 0x52, DIV: 79 | (1 << 9), FRAC: 2048 << 3},
     (200_000_000,) * 7),
    ('pll-hsi-div2', 0, {CR: 1 << 3, CFG: 3 << 3, SEL: 4 << 4, DIV: 49 | (1 << 9)},
     (200_000_000,) * 7),
    ('pll-csi', 0, {CFG: 3 << 3, SEL: 0x21, DIV: 127 | (1 << 9)}, (128_000_000,) * 7),
    ('pll-above-device-limit', 25_000_000, {CFG: 3 << 3, SEL: 0x52, DIV: 0x0101019F}, ()),
    ('pll-no-source', 0, {CFG: 3 << 3, SEL: 0x53}, ()),
    ('pll-zero-m', 25_000_000, {CFG: 3 << 3, SEL: 2}, ()),
    ('system-reserved', 0, {CFG: 7 << 3}, ()),
    ('changed-source', 0, {}, ()),
    ('domain-dividers', 0, {D1: 0x95A, D2: 0x460, D3: 0x70},
     (64_000_000, 16_000_000, 2_000_000, 250_000, 1_000_000, 500_000, 125_000)),
)


def observe(out, target):
    image = (out / (NAME + '.bin')).read_bytes()
    symbols = read_symbols(out / (NAME + '.symbols.txt'))
    entry, = (value for name, value in symbols.items() if name.endswith('_$$_PROBE$LONGWORD'))
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address, size in ((target.flash_base, target.flash_bytes), (target.ram_base, target.ram_bytes),
                          (0xE000E000, 0x2000), (RCC & ~0xFFF, 0x1000)):
        cpu.mem_map(address, size)
    cpu.mem_write(target.flash_base, image)
    stack, _ = struct.unpack_from('<II', image)
    data, end = (symbols[name] for name in ('_data', '_edata'))
    src = symbols['_etext'] - target.flash_base
    cpu.mem_write(data, image[src:src + end - data])
    stop = target.flash_base + target.flash_bytes - 4
    cases = {}
    for case, external, registers, expected in CASES:
        for index in ALL:
            store(cpu, RCC + index, registers.get(index, 0))
        cpu.mem_write(RESULTS, b'\xA5' * 32)
        cpu.reg_write(UC_ARM_REG_R0, external)
        cpu.reg_write(UC_ARM_REG_SP, stack)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
        reads = []

        def observe_rcc(machine, _access, address, width, _value, _context):
            assert width == 4 and address - RCC in ALL
            if case == 'changed-source' and address == RCC + CFG and address in reads:
                store(machine, address, 1 << 3)
            reads.append(address)

        def reject_write(_machine, _access, address, _width, _value, _context):
            raise AssertionError(f'Clock reader wrote RCC at {address:#x}')

        h1 = cpu.hook_add(UC_HOOK_MEM_READ, observe_rcc, begin=RCC, end=RCC + 0xFF)
        h2 = cpu.hook_add(UC_HOOK_MEM_WRITE, reject_write, begin=RCC, end=RCC + 0xFF)
        cpu.emu_start(entry | 1, stop, count=100_000)
        cpu.hook_del(h1)
        cpu.hook_del(h2)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop
        result = struct.unpack('<8I', cpu.mem_read(RESULTS, 32))
        assert result == ((1, *expected) if expected else (0,) * 8), (case, result)
        assert reads[0] == RCC + CFG
        cases[case] = result
    return cases


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    report = {}
    for name in TARGETS:
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            result = apc.build(source, [], out, profile, target=name, libraries=('clock-tree-h7',))
            cases = observe(out, get_target(name))
            report[name + '/' + profile] = {'flashBytes': result['flashBytes'], 'cases': cases}
            print(name, profile, len(cases), 'read-only clock configurations pass', flush=True)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
