"""Compare GOZ-G2T timer and encoder initialization against the archived ARM image."""

import argparse
import hashlib
import json
from pathlib import Path

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

from run_f767_goz_uart import FLASH, build_machine, load, read_symbols, store


REFERENCE_SHA = '5d61a34a2e54a3f4a3bf61de1a880bbb2a19f51f90dbd3550caefc15fec629ac'
REFERENCE_INIT = 0x08012730
TIMER_BASES = (0x40000000, 0x40000400, 0x40000800, 0x40010000, 0x40010400)
TIMER_OFFSETS = (0, 8, 12, 16, 24, 32, 36, 40, 44, 52)
TIMERS = tuple(base + offset for base in TIMER_BASES for offset in TIMER_OFFSETS)
GPIO = tuple(base + offset for base in (0x40020400, 0x40020800, 0x40020C00, 0x40021000)
             for offset in (0, 4, 8, 12, 32, 36))
CLOCKS = (0x40023830, 0x40023840, 0x40023844)
NVIC = (0xE000E100, 0xE000E104)
SEEDS = (0, 0x000055AA, 0xAAAA5555, 0xFFFFFFFF)
EXIT = FLASH + 0x200000


def trace_initialization(image, address, seed):
    first_region = 0x20000
    cpu = build_machine(image[:first_region])
    if len(image) > first_region:
        cpu.mem_map(FLASH + first_region, EXIT - FLASH - first_region)
        cpu.mem_write(FLASH + first_region, image[first_region:])
    cpu.reg_write(UC_ARM_REG_LR, EXIT | 1)
    for register in TIMERS + GPIO + CLOCKS:
        store(cpu, register, seed)
    timer_writes = []
    irq_writes = []

    def peripheral_write(_cpu, _op, register, width, value, _):
        assert width == 4, (hex(register), width)
        if register in TIMERS:
            timer_writes.append((register, value))
        else:
            assert register in GPIO or register in CLOCKS, hex(register)

    def system_write(_cpu, _op, register, width, value, _):
        assert register in NVIC and width == 4, (hex(register), width)
        irq_writes.append((register, value))

    cpu.hook_add(UC_HOOK_MEM_WRITE, peripheral_write, begin=0x40000000, end=0x4002FFFF)
    cpu.hook_add(UC_HOOK_MEM_WRITE, system_write, begin=0xE000E000, end=0xE000FFFF)
    cpu.emu_start(address | 1, EXIT, count=30000)
    assert cpu.reg_read(UC_ARM_REG_PC) == EXIT
    assert len(timer_writes) >= 100 and len(irq_writes) == 5
    return timer_writes, irq_writes, {a: load(cpu, a) for a in TIMERS + GPIO + CLOCKS}


def compare(reference, candidate, seed):
    ref_timers, ref_irq, ref_registers = reference
    timers, irq, registers = candidate
    assert timers == ref_timers, (hex(seed), 'timer writes', timers, ref_timers)
    assert irq == ref_irq, (hex(seed), 'NVIC writes', irq, ref_irq)
    delta = {hex(a): (hex(v), hex(ref_registers[a])) for a, v in registers.items()
             if v != ref_registers[a]}
    assert not delta, (hex(seed), 'register values', delta)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native', type=Path)
    parser.add_argument('artifacts', type=Path, nargs='+')
    args = parser.parse_args()
    native = args.native.read_bytes()
    assert hashlib.sha256(native).hexdigest() == REFERENCE_SHA
    expected = {seed: trace_initialization(native, REFERENCE_INIT, seed) for seed in SEEDS}
    for path in args.artifacts:
        meta = json.loads((path/'build-result.json').read_bytes())
        name = Path(meta['elf']).stem
        image = (path/(name + '.bin')).read_bytes()
        assert hashlib.sha256(image).hexdigest() == meta['sha256']
        symbols = read_symbols(path/(name + '.symbols.txt'))
        for seed in SEEDS:
            actual = trace_initialization(image, symbols['UTIMERS_$$_TIMERSINIT'], seed)
            compare(expected[seed], actual, seed)
        print(json.dumps({'profile': meta['profile'], 'cases': len(SEEDS),
                          'timerWritesPerCase': len(actual[0]), 'nvicWritesPerCase': len(actual[1]),
                          'registerValuesPerCase': len(actual[2]), 'sha256': meta['sha256']}))


if __name__ == '__main__':
    main()
