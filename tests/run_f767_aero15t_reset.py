"""Run full Aero15t images from their reset vector to the first application initializer."""

import argparse
import json
from pathlib import Path
import struct

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP

from audit_aero15t_dtcm_startup import OVERLAY_START, OVERLAY_END
from compat.goz_window_uart5_rx import AERO_WINDOW_START, BYTES
from run_f767_clock_startup import RCC_CR, RCC_PLL, RCC_CFG, RCC_APB1, PWR_CR, PWR_CSR, FLASH_ACR
from run_f767_goz_uart import FLASH, build_machine, load, read_symbols, store


CPACR = 0xE000ED88


def observe(out):
    image = (out / 'Aero15t.bin').read_bytes()
    symbols = read_symbols(out / 'Aero15t.symbols.txt')
    result = json.loads((out / 'build-result.json').read_text(encoding='utf-8'))
    clock = 'MIKROCLOCKHSE8F767_$$_STARTSYSTEMCLOCK' in symbols
    cpu = build_machine(image)
    stack, reset = struct.unpack_from('<II', image)
    assert reset & 1 and FLASH <= (reset & ~1) < FLASH + len(image) and stack % 8 == 0
    cpu.reg_write(UC_ARM_REG_SP, stack)

    lengths = {OVERLAY_START: OVERLAY_END - OVERLAY_START,
               AERO_WINDOW_START: BYTES,
               symbols['_bss_start']: symbols['_bss_end'] - symbols['_bss_start']}
    for address, size in lengths.items():
        cpu.mem_write(address, b'\xA5' * size)
    store(cpu, RCC_CR, 0x83)
    store(cpu, RCC_PLL, 0x24003010)
    rcc_status = {RCC_CR: 0x83, RCC_CFG: 0, PWR_CR: 0}
    writes = []

    def mmio(machine, access, addr, width, value, _context):
        assert width == 4, (hex(addr), width)
        if access != UC_MEM_READ:
            writes.append((addr, value))
            if addr in rcc_status:
                rcc_status[addr] = value
        elif addr == RCC_CR:
            control = rcc_status[RCC_CR]
            store(machine, addr, control | ((control & 0x01010000) << 1))
        elif addr == PWR_CSR:
            voltage = rcc_status[PWR_CR]
            store(machine, addr, (voltage & 0x30000) | 0x4000)
        elif addr == RCC_CFG:
            config = rcc_status[RCC_CFG]
            store(machine, addr, (config & ~0xC) | ((config & 3) << 2))

    for addr in (RCC_CR, RCC_PLL, RCC_CFG, RCC_APB1, PWR_CR, PWR_CSR, FLASH_ACR):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, mmio, begin=addr, end=addr+3)

    initializer = symbols['UTIMERS_$$_TIMERSINIT']

    def stop(machine, _addr, _width, _context):
        machine.emu_stop()

    data, edata, etext = (symbols[name] for name in ('_data', '_edata', '_etext'))
    checked = []

    def memory_initialized(machine, _addr, _width, _context):
        for address, size in lengths.items():
            assert not any(machine.mem_read(address, size)), hex(address)
        assert machine.mem_read(data, edata - data) == image[etext - FLASH:etext - FLASH + edata - data]
        checked.append(True)

    program = symbols['PASCALMAIN']
    cpu.hook_add(UC_HOOK_CODE, memory_initialized, begin=program, end=program)
    for address in (initializer, symbols['_haltproc']):
        cpu.hook_add(UC_HOOK_CODE, stop, begin=address, end=address)
    cpu.emu_start(reset, 0, count=2_000_000)
    assert cpu.reg_read(UC_ARM_REG_PC) == initializer, hex(cpu.reg_read(UC_ARM_REG_PC))
    assert checked == [True]
    assert load(cpu, CPACR) & 0xF00000 == 0xF00000
    if clock:
        assert (RCC_PLL, 0x29403604) in writes
        assert (RCC_CFG, 0x9402) in writes
        assert rcc_status[RCC_CR] & 0x1050000 == 0x1050000
    else:
        assert not writes
    return {'sha256': result['sha256'], 'reached': 'TimersInit', 'clearedBytes': sum(lengths.values()),
            'initializedDataBytes': edata - data, 'modeledNucleoClock': clock, 'hardwareTested': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images', type=Path, nargs='+')
    args = parser.parse_args()
    for out in args.images:
        result = observe(out)
        (out / 'reset-observation.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
        print(out, result, flush=True)


if __name__ == '__main__':
    main()
