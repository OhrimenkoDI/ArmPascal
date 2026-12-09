"""Measure fixed F401 timer initialization in complete GozStend images with exact MMIO traces."""
import argparse
import json
from pathlib import Path
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP

import run_goz_f401_full as full
import run_timer_inputs as inputs
import run_timer_tick as tick


INPUT_ENTRY = 'MIKROTIMERINPUTSF401_$$_APCINITEXTERNALPULSEINPUTS'
TICK_ENTRY = 'MIKROTIMERTICKF401_$$_APCINITF401TIMER2TICK'
DSB = bytes.fromhex('bff34f8f')


def initialization_cases():
    input_traces = []

    def collect(_output, _target, trace, **options):
        if options.get('halt'):
            return None
        # The probe reads three counters after the initializer returns.
        input_traces.append(trace[:-3])
        return inputs.COUNT, {}

    with patch.object(inputs.config, 'observe', collect):
        inputs.cases(None, None)

    _, tick_ready, _ = tick.traces()[0]
    _, tick_delayed, _ = tick.traces()[1]
    # Exclude the IRQ flag read and optional clear that follow initialization.
    return {
        'TIM1/TIM5 no wait': (INPUT_ENTRY, input_traces[0]),
        'TIM1/TIM5 three reads before ready': (INPUT_ENTRY, input_traces[1]),
        'TIM2 no wait': (TICK_ENTRY, tick_ready[:-1]),
        'TIM2 two reads before ready': (TICK_ENTRY, tick_delayed[:-2]),
    }


def trace(path, symbol, events):
    symbols = full.symbols_at(path.with_suffix('.symbols.txt'))
    stop = symbols['PASCALMAIN']
    cpu, _ = full.adxl.prepare_image(path.read_bytes(), full.TARGET,
                                     flash_base=full.TARGET.flash_base, stop_before=stop)
    sp = cpu.reg_read(UC_ARM_REG_SP)
    cpu.reg_write(UC_ARM_REG_LR, stop | 1)
    steps, index = 0, 0

    def instruction(uc, pc, width, _user):
        nonlocal steps, index
        if pc == stop:
            uc.emu_stop()
            return
        assert pc != symbols['_haltproc']
        steps += 1
        if width == len(DSB) and bytes(uc.mem_read(pc, width)) == DSB:
            assert events[index] == ('dsb',)
            index += 1

    def mmio(uc, access, address, width, value, _user):
        nonlocal index
        read = access == UC_MEM_READ
        event = ('read' if read else 'write', address, width)
        expected = events[index]
        assert expected[:3] == event, (expected, event)
        if read:
            uc.mem_write(address, struct.pack('<I', expected[3]))
        else:
            assert value == expected[3], (expected, value)
        index += 1

    cpu.hook_add(UC_HOOK_CODE, instruction)
    for lower, upper in ((0x40000000, 0x43FFFFFF), (0xE000E100, 0xE000E17F)):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, mmio, begin=lower, end=upper)
    cpu.emu_start(symbols[symbol] | 1, 0, count=4000)
    assert index == len(events) and cpu.reg_read(UC_ARM_REG_PC) == stop
    assert cpu.reg_read(UC_ARM_REG_SP) == sp
    return steps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    cases = initialization_cases()
    rows = {}
    for profile in ('release', 'debug'):
        rows[profile] = {}
        for case, (symbol, events) in cases.items():
            old, new = (
                trace(directory / profile / 'MyProject.bin', symbol, events)
                for directory in (args.before, args.after)
            )
            rows[profile][case] = {'before': old, 'after': new, 'mmioAndBarrierEvents': len(events)}
    encoded = json.dumps(rows, indent=2) + '\n'
    if args.report:
        args.report.write_text(encoded, encoding='utf-8')
    else:
        print(encoded, end='')


if __name__ == '__main__':
    main()
