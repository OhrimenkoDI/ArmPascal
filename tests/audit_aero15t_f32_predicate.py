"""Execute the isolated archived binary32 predicate and observe its two reads."""

import itertools
import json
import math
import re
import struct

from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA, ROOT, machine_bytes
from compat.corpus import sha
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_PC, UC_CPU_ARM_CORTEX_A7)


START, END = 0x0800C95A, 0x0800C9A2
INPUT, FLAGS = 0x2000F400, 0x2000F300
MASK = 1 << 11
LOW, HIGH = 0xBF8CCCCD, 0x42480000
WORD = struct.Struct('<I')
FLOAT = struct.Struct('<f')
LITERALS = {
    0x0800CAF0: ('_MainVar+768', FLAGS),
    0x0800CB1C: ('_MainVar+1024', INPUT),
    0x0800CB20: ('#-1081291571', LOW),
    0x0800CB24: ('#1112014848', HIGH),
}
VALUES = (0, 0x80000000, 1, 0x80000001, LOW+1, LOW, LOW-1, HIGH-1, HIGH, HIGH+1,
          0xFF800000, 0x7F800000, 0x7FC00001, 0x7F800001)


def real(bits):
    return FLOAT.unpack(WORD.pack(bits))[0]


def check(code, first, second, before):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A7)
    cpu.reg_write(UC_ARM_REG_C1_C0_2, 0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    cpu.reg_write(UC_ARM_REG_FPSCR, 0)
    cpu.mem_map(0x0800C000, 0x1000)
    cpu.mem_map(0x2000F000, 0x1000)
    cpu.mem_write(START, code)
    for address, (_, literal) in LITERALS.items():
        cpu.mem_write(address, WORD.pack(literal))
    cpu.mem_write(INPUT, WORD.pack(first))
    cpu.mem_write(FLAGS, WORD.pack(before))
    events = []

    def observe(machine, operation, address, width, value, _):
        if operation == UC_MEM_READ:
            if address == INPUT and events:
                machine.mem_write(INPUT, WORD.pack(second))
            value = WORD.unpack(machine.mem_read(address, width))[0]
            events.append(('read', address, width, value))
        else:
            events.append(('write', address, width, value))

    for address in (INPUT, FLAGS):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe, begin=address, end=address)
    cpu.emu_start(START | 1, END, count=100)
    assert cpu.reg_read(UC_ARM_REG_PC) == END
    a, b = real(first), real(second)
    expected = (before & ~MASK) | (MASK if not a >= real(LOW) or b > real(HIGH) else 0)
    assert events == [
        ('read', INPUT, 4, first), ('read', INPUT, 4, second),
        ('read', FLAGS, 4, before), ('write', FLAGS, 4, expected),
    ], (hex(first), hex(second), events)
    invalid = cpu.reg_read(UC_ARM_REG_FPSCR) & 1
    assert invalid == (math.isnan(a) or math.isnan(b)), (hex(first), hex(second), invalid)
    return bool(expected & MASK) != (a < real(LOW) or b > real(HIGH))


def main():
    assert sha(LISTING) == LISTING_SHA
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in re.findall(
        r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)',
        LISTING.read_text(encoding='cp1251'), re.M)}
    for address, (operand, _) in LITERALS.items():
        assert rows[address][1] == operand
    code = machine_bytes(rows, START, END)
    cases, differences = 0, 0
    for first, second, old in itertools.product(VALUES, VALUES, (0, MASK)):
        differences += check(code, first, second, (0xA557D474 & ~MASK) | old)
        cases += 1
    result = {'listingSha256': LISTING_SHA, 'cases': cases,
              'predicateDifferencesFromOrderedComparison': differences,
              'lowBits': hex(LOW), 'highBits': hex(HIGH), 'hardwareTested': False}
    output = ROOT / 'build/aero15t-f32-predicate-audit'
    output.mkdir(parents=True, exist_ok=True)
    (output/'results.json').write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print(result)


if __name__ == '__main__':
    main()
