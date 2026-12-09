"""Verify the archived Aero15t startup clearing routine in isolation."""

import json
from pathlib import Path
import re
import struct

from compat.corpus import sha, verify_snapshot
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


ROOT = Path(__file__).resolve().parents[1]
LISTING = ROOT / 'legacy-snapshots/listings-20261207/Aero15t/Aero15t.lst'
LISTING_SHA = '6e196911a7378dcb7d5a11e5f4809d1f1e6ac90b971b977933722232a64e01ed'
PROJECT = ROOT / 'legacy-snapshots/autonomy-20261206/Aero15t'
INCLUDES = ROOT / 'legacy-snapshots/include-dependencies/3ce0184da6850537'
WRAPPER = 0x08010610
CLEAR = 0x0800DDF4
STOP = 0x08010630
INITIAL_SP = 0x2007FFFC
DTCM = 0x20000000
DTCM_SIZE = 0x10000
OVERLAY_START = 0x2000EFFC
OVERLAY_END = 0x2000F5D8


def machine_bytes(rows, first, last):
    data = bytearray()
    while first + len(data) < last:
        opcode, operand = rows[first + len(data)]
        if operand.startswith('#'):
            data.extend(struct.pack('<I', int(operand[1:])))
            continue
        halves = [opcode[i:i+4] for i in range(0, len(opcode), 4)]
        assert len(opcode) in (4, 8)
        data.extend(struct.pack('<' + 'H' * len(halves), *(int(half, 16) for half in halves)))
    assert first + len(data) == last
    return bytes(data)


def main():
    before = [verify_snapshot(path) for path in (PROJECT, INCLUDES)]
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in
            re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)}
    assert int(rows[0x08000000][1]) == INITIAL_SP
    assert rows[0x08010624][1] == f'#{DTCM}' and rows[0x08010628][1] == f'#{OVERLAY_END}'
    assert int(rows[0x0801061A][1].split()[1]) == CLEAR
    assert int(rows[0x0800F748][1].split()[1]) == WRAPPER
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(0x0800D000, 0x4000)
    cpu.mem_map(DTCM, DTCM_SIZE)
    cpu.mem_map(0x2007F000, 0x1000)
    cpu.mem_write(CLEAR, machine_bytes(rows, CLEAR, 0x0800DE2E))
    cpu.mem_write(WRAPPER, machine_bytes(rows, WRAPPER, 0x0801062C))
    cpu.mem_write(DTCM, b'\xA5' * DTCM_SIZE)
    cpu.reg_write(UC_ARM_REG_SP, INITIAL_SP)
    cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    next_address = DTCM
    stores = 0

    def write_hook(_cpu, _access, address, width, value, _user):
        nonlocal next_address, stores
        if DTCM <= address < DTCM + DTCM_SIZE:
            assert (address, width, value) == (next_address, 4, 0), (address, width, value, next_address)
            next_address += width
            stores += 1

    cpu.hook_add(UC_HOOK_MEM_WRITE, write_hook)
    cpu.emu_start(WRAPPER | 1, STOP, count=100_000)
    assert cpu.reg_read(UC_ARM_REG_SP) == INITIAL_SP
    assert next_address == OVERLAY_END
    assert cpu.mem_read(OVERLAY_START, 1500) == bytes(1500)
    assert cpu.mem_read(OVERLAY_END, DTCM + DTCM_SIZE - OVERLAY_END) == b'\xA5' * (DTCM + DTCM_SIZE - OVERLAY_END)
    assert [verify_snapshot(path) for path in (PROJECT, INCLUDES)] == before
    result = {'listingSha256': LISTING_SHA, 'wrapper': hex(WRAPPER), 'clearRoutine': hex(CLEAR),
              'firstStore': hex(DTCM), 'firstUntouched': hex(OVERLAY_END), 'wordStores': stores,
              'overlayBytesZeroed': 1500, 'hardwareTested': False}
    output = ROOT / 'build/aero15t-dtcm-startup-audit'
    output.mkdir(parents=True, exist_ok=True)
    (output / 'results.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(stores, '32-bit stores;', result['firstStore'], 'to', result['firstUntouched'], 'exclusive')


if __name__ == '__main__':
    main()
