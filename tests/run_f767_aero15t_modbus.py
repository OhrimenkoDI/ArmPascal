"""Compare the full Aero15t Modbus module with archived Thumb and a CRC oracle."""

import argparse
import itertools
from pathlib import Path
import json

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)

import apc
from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
from compat.goz_window_uart5_rx import AERO_WINDOW_START
from run_crc16 import crc16
from run_f767_aero15t_real_to_int import DELTAS, SETTINGS, prepared
from run_f767_goz_uart import EXIT, FLASH, load, read_symbols, store
from run_f767_i2c2_runtime import call
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/aero15t-modbus-full'
SCHEDULE = (0, 462, 925, 1388, 1851, 2314)
START, SEND, READ = 0x0800A2A8, 0x0800895C, 0x0800845C
TIMER, CHANNEL = 0x2000ADE2, 0x200084DF
ANGLES = {
    5: (0x080085C6, 0x080085DC, 0x0800867C, 0x2000F428),
    6: (0x0800860C, 0x08008622, 0x08008690, 0x2000F42C),
}
ARGUMENTS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)


def packet(payload):
    return payload + crc16(payload).to_bytes(2, 'big')


def u16(cpu, address):
    return int.from_bytes(cpu.mem_read(address, 2), 'little')


def tick(cpu, entry, timer, channel, value):
    cpu.mem_write(timer, value.to_bytes(2, 'little'))
    cpu.mem_write(channel, b'\xFF')
    call(cpu, entry)
    return u16(cpu, timer), cpu.mem_read(channel, 1)[0]


def archived():
    blocks = {'schedule': (START, 0x0800A39A, (0x0800A39C, 0x0800A3A0))}
    blocks.update({channel: (start, stop, (literal, 0x08008680))
                   for channel, (start, stop, literal, _) in ANGLES.items()})
    image = bytearray(native(blocks, listing=LISTING, checksum=LISTING_SHA))
    for address in (SEND, READ):
        image[address-FLASH:address-FLASH+2] = b'\x70\x47'
    cpu = prepared(bytes(image))
    requests = []

    def sent(machine, _pc, _size, _context):
        addr, function, register, count = [machine.reg_read(reg) for reg in ARGUMENTS]
        requests.append(packet(bytes((addr, function)) + register.to_bytes(2, 'big') + count.to_bytes(2, 'big')))

    cpu.hook_add(UC_HOOK_CODE, sent, begin=SEND, end=SEND)
    cycles = sorted({0, 2777, 0xFFFF, *(value + offset for value in SCHEDULE for offset in (-1, 0, 1)
                                       if value + offset >= 0)})
    states = {}
    for value in cycles:
        requests.clear()
        change = tick(cpu, START, TIMER, CHANNEL, value)
        assert change == (value-1 if value else 2777,
                          SCHEDULE.index(value)+1 if value in SCHEDULE else 0xFF)
        assert len(requests) == int(value in SCHEDULE)
        states[value] = change, list(requests)

    angles = {}
    assert load(cpu, 0x08008680) == 0x40628F5C
    for channel, value, settings in itertools.product(ANGLES, DELTAS, SETTINGS):
        start, stop, _, address = ANGLES[channel]
        store(cpu, address, value)
        cpu.reg_write(UC_ARM_REG_FPSCR, settings)
        cpu.emu_start(start | 1, stop, count=200)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop
        angles[channel, value, settings] = load(cpu, address), cpu.reg_read(UC_ARM_REG_FPSCR)
    return states, angles


def compare(out, states, angles):
    profile = out.parent.name + '/' + out.name
    symbols = read_symbols(out / 'Aero15t.symbols.txt')
    cpu = prepared((out / 'Aero15t.bin').read_bytes(), symbols)
    timer = symbols['U_$UMODBUS_$$_RTIMERMODBUS']
    channel_byte = symbols['U_$UMODBUS_$$_TCHANEL']
    uart_start = symbols['U_$UUART5DMA_$$_UART5STRBUF']
    uart_end = symbols['U_$UUART5DMA_$$_UART5ENDBUF']
    oven = symbols['U_$UVARTTIMERS_$$_TIMEROVEN']
    transmit = symbols['UUART5DMA_$$_SENDBUFUART5DMA$PBYTE$LONGWORD']
    requests = []

    def sent(machine, _pc, _size, _context):
        address, size = machine.reg_read(UC_ARM_REG_R0), machine.reg_read(UC_ARM_REG_R1)
        requests.append(bytes(machine.mem_read(address, size)))
        machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

    cpu.hook_add(UC_HOOK_CODE, sent, begin=transmit, end=transmit)
    for value, expected in states.items():
        requests.clear()
        change = tick(cpu, symbols['UMODBUS_$$_MODBUSREALTIME'], timer, channel_byte, value)
        assert (change, requests) == expected, (profile, value, change, requests, expected)

    read = symbols['UMODBUS_$$_MODBUSREAD']
    for (channel, value, settings), expected in angles.items():
        _, _, _, address = ANGLES[channel]
        data = packet(bytes.fromhex('10 03 04') + value.to_bytes(4, 'big'))
        cpu.mem_write(AERO_WINDOW_START, data)
        cpu.mem_write(uart_start, bytes((len(data),)))
        cpu.mem_write(uart_end, b'\x00')
        cpu.mem_write(channel_byte, bytes((channel,)))
        cpu.mem_write(oven, b'\x00\x00')
        cpu.reg_write(UC_ARM_REG_FPSCR, settings)
        call(cpu, read)
        actual = load(cpu, address), cpu.reg_read(UC_ARM_REG_FPSCR)
        assert actual == expected, (profile, channel, value, settings, actual, expected)
        assert u16(cpu, oven) == 25 and cpu.mem_read(uart_end, 1)[0] == len(data)

    result = json.loads((out / 'build-result.json').read_text(encoding='utf-8'))
    return {'schedulingCases': len(states), 'angleCases': len(angles), 'sha256': result['sha256']}


def main():
    states, angles = archived()
    report = {}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', type=Path, action='append', default=[])
    args = parser.parse_args()
    outputs = [*(WORK / profile for profile in ('debug', 'release')), *args.image]
    for out in outputs:
        profile = out.parent.name + '/' + out.name
        report[profile] = compare(out, states, angles)
        print(profile, len(states), 'timer cases, six CRC-checked requests and',
              len(angles), 'angular responses match archived behavior', flush=True)
    (WORK / 'modbus-machine.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
