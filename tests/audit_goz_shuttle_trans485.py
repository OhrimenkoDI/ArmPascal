"""Trace the archived GOZ-Shuttle Trans485 byte-input prefix."""

import json
from pathlib import Path
import re
import struct

from arm_emulator import Uc
from audit_aero15t_dtcm_startup import machine_bytes
from audit_shuttle_mainvar import LISTING, LISTING_SHA, PROJECT
from compat.corpus import sha, verify_snapshot
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


WORK = Path(__file__).resolve().parents[1] / 'build/f767-shuttle-trans485'
SOURCE = PROJECT / 'uTranslate.mpas'
PREFIX, PARSE, RETURN = 0x08005858, 0x0800589C, 0x08007966
STATE, BUFFER, STACK = 0x2000EE74, 0x20042EA8, 0x20010000
STATES = (0, 127, 255)


def opcode_rows():
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    ordinary = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in ordinary}
    assert rows[0x0800585E][1] == 'CMP\tR0, #36'
    assert rows[0x0800586C][1] == 'CMP\tR0, #13'
    assert rows[0x08005870][1] == 'MOVS\tR0, #0'
    assert rows[0x0800588C][1] == 'STRB\tR0, [R1, #0]'
    assert rows[0x08005896][1].startswith('CBZ\tR0,')
    assert rows[0x08005BC4] == ('EE742000', 'uTranslate_state+0')
    assert rows[0x08005BC8] == ('2EA82004', 'uTranslate_Arh+0')
    assert rows[0x0801295A][1] == 'LDRB\tR0, [R0, #0]'
    assert rows[0x08012960][1] == 'BL\t_Trans485+0'
    return rows


def expected_case(original, byte):
    if byte == 36:
        return RETURN, 0, [('write', STATE, 1, 0)]
    value = 0 if byte == 13 else byte
    final = (original + 1) & 255
    return (PARSE if value == 0 else RETURN), final, [
        ('read', STATE, 1, original), ('read', STATE, 1, original),
        ('write', BUFFER + original, 1, value), ('read', STATE, 1, original),
        ('write', STATE, 1, final)]


def archive_cases():
    rows = opcode_rows()
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base in (PREFIX & ~0xFFF, RETURN & ~0xFFF, STATE & ~0xFFF, BUFFER & ~0xFFF, STACK):
        cpu.mem_map(base, 0x1000)
    cpu.mem_write(PREFIX, machine_bytes(rows, PREFIX, PARSE))
    cpu.mem_write(0x08005BC4, struct.pack('<II', STATE, BUFFER))
    operations = []
    destination = []

    def boundary(machine, address, _width, _):
        if address in (RETURN, PARSE):
            destination.append(address)
            machine.emu_stop()

    def capture(machine, access, addr, width, value, _):
        if addr != STATE and not BUFFER <= addr < BUFFER + 256:
            return
        if access == UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(addr, width), 'little')
        operations.append(('read' if access == UC_MEM_READ else 'write', addr, width, value))

    cpu.hook_add(UC_HOOK_CODE, boundary)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, capture)
    report = []
    for initial in STATES:
        for byte in range(256):
            operations.clear()
            destination.clear()
            cpu.mem_write(STATE, bytes((initial,)))
            cpu.mem_write(BUFFER, bytes((0xA7,))*256)
            cpu.reg_write(UC_ARM_REG_R0, byte)
            cpu.reg_write(UC_ARM_REG_SP, STACK)
            cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
            cpu.emu_start(PREFIX | 1, 0, count=35)
            target, state, expected = expected_case(initial, byte)
            assert destination == [target] and operations == expected, (initial, byte, operations)
            assert cpu.mem_read(STATE, 1)[0] == state and cpu.mem_read(STACK + 12, 1)[0] == 255
            memory = bytes(cpu.mem_read(BUFFER, 256))
            wanted = bytearray((0xA7,))*256
            if byte != 36:
                wanted[initial] = 0 if byte == 13 else byte
            assert memory == wanted, (initial, byte)
            report.append({'byte': byte, 'initialState': initial, 'finalState': state,
                           'next': 'parse' if target == PARSE else 'return', 'trace': operations.copy()})
    return report


def main():
    before = verify_snapshot(PROJECT)
    cases = archive_cases()
    assert verify_snapshot(PROJECT) == before and sha(LISTING) == LISTING_SHA
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / 'archive.json').write_text(json.dumps({
        'sourceSha256': sha(SOURCE), 'listingSha256': LISTING_SHA, 'cases': cases,
        'hardwareTested': False,
    }, indent=2) + '\n', encoding='utf-8')
    print(f'{len(cases)} archived byte-prefix cases passed')


if __name__ == '__main__':
    main()
