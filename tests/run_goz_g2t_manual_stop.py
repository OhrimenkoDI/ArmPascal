"""Execute GOZ-G2T's archived and ARM Pascal manual emergency-stop bit fragments."""

import argparse
import hashlib
import itertools
import re
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

import apc
from audit_aero15t_dtcm_startup import machine_bytes
from compat.corpus import verify_snapshot
from run_dma_config import write
from run_f767_goz_uart import EXIT, FLASH, SP, build_machine, load, read_symbols, store
from run_goz_g2t_irq_org import LISTING, LISTING_SHA
from test_goz_g2t_manual_stop import BODY, CONSUMER, OWNER, SOURCES, TARGET


WORK = apc.ROOT / 'build/goz-g2t-manual-stop'
NAME = 'G2TManualStopProbe'
MAIN_STATUS = 0x2000F000
SET_START, SET_END = 0x08005462, 0x0800546C
RESET_START, RESET_CLEARED, RESET_SKIPPED = 0x08005522, 0x08005538, 0x080055A6
LITERAL = 0x080056C0
SEEDS = (0, 1, 0xFFFFFFFF, 0xFFFFFFFE, 0x40000001, 0x80000001, 0xA55A00FE, 0x5AA50011,
         *(1 << bit for bit in range(1, 32)))


def sources():
    owner = write(WORK/'inputs/uPerf.mpas', OWNER)
    consumer = write(WORK/'inputs/uTranslate.mpas', CONSUMER.format(body=BODY))
    program = write(WORK/'inputs'/(NAME+'.mpas'), f'''program {NAME};
uses uTranslate;
begin Apply(1); Apply(2); Apply(3); Apply(4); while true do; end.
''')
    return program, owner, consumer


def native_code():
    data = LISTING.read_bytes()
    assert hashlib.sha256(data).hexdigest() == LISTING_SHA
    source = data.decode('cp1251')
    assert re.search(r'^0x2000F000\s+\[4\]\s+_MainStatus\s*$', source, re.M)
    assert re.search(r'^0x2000F000\s+\[0\]\s+_msManEmerStop\s*$', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in
            re.findall(r'^0x([\dA-Fa-f]+)\s+0x([\dA-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)}
    image = bytearray(LITERAL - FLASH + 4)
    for first, last, source_line in ((SET_START, SET_END, 226), (RESET_START, RESET_CLEARED, 255)):
        published_entry = re.search(rf'^;uTranslate.mpas, {source_line} ::.*\n0x([\dA-Fa-f]+)', source, re.M)[1]
        assert int(published_entry, 16) == first
        image[first-FLASH:last-FLASH] = machine_bytes(rows, first, last)
    assert rows[LITERAL][1].startswith('_msManEmerStop')
    raw_literal = machine_bytes(rows, LITERAL, LITERAL+4)
    assert struct.unpack('<I', raw_literal)[0] == MAIN_STATUS
    image[LITERAL-FLASH:LITERAL-FLASH+4] = raw_literal
    return bytes(image)


def observe(image, entry, stop, seed, command):
    cpu = build_machine(image)
    cpu.reg_write(UC_ARM_REG_R0, command)
    for address, value in ((MAIN_STATUS-4, 0x11223344), (MAIN_STATUS, seed), (MAIN_STATUS+4, 0xAABBCCDD)):
        store(cpu, address, value)
    trace = []

    def flag(machine, access, address, width, value, _):
        if access == UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(address, width), 'little')
        trace.append(('read' if access == UC_MEM_READ else 'write', address, width, value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, flag, begin=MAIN_STATUS-4, end=MAIN_STATUS+7)
    cpu.emu_start(entry | 1, stop, count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == SP
    assert load(cpu, MAIN_STATUS-4) == 0x11223344 and load(cpu, MAIN_STATUS+4) == 0xAABBCCDD
    return trace, load(cpu, MAIN_STATUS)


def expected(seed, command):
    read = ('read', MAIN_STATUS, 4, seed)
    if command == 1:
        return [read, ('write', MAIN_STATUS, 4, seed | 1)], seed | 1
    if command == 2:
        if seed & 1:
            return [read, read, ('write', MAIN_STATUS, 4, seed & ~1)], seed & ~1
        return [read], seed
    return [], seed


def check_native(native):
    for seed, command in itertools.product(SEEDS, (1, 2)):
        if command == 1:
            first, last = SET_START, SET_END
        else:
            first, last = RESET_START, RESET_CLEARED if seed & 1 else RESET_SKIPPED
        assert observe(native, first, last, seed, command) == expected(seed, command), (seed, command)


def compile_probes():
    source, owner, consumer = sources()
    for profile in ('debug', 'release'):
        apc.build(source, [owner, consumer], WORK/profile, profile, target=TARGET)


def verify():
    for profile in ('debug', 'release'):
        folder = WORK/profile
        image = (folder/(NAME+'.bin')).read_bytes()
        entry = read_symbols(folder/(NAME+'.symbols.txt'))['UTRANSLATE_$$_APPLY$BYTE']
        for seed, command in itertools.product(SEEDS, (1, 2, 3, 4)):
            actual = observe(image, entry, EXIT, seed, command)
            assert actual == expected(seed, command), (profile, seed, command, actual, expected(seed, command))
        print(profile, 4*len(SEEDS), 'matching complete RAM traces. SHA-256', hashlib.sha256(image).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--compile', action='store_true', help='Compile both probe profiles and verify')
    group.add_argument('--compile-only', action='store_true', help='Compile both profiles')
    group.add_argument('--archive-only', action='store_true', help='Verify stored Thumb code only')
    args = parser.parse_args()
    verify_snapshot(SOURCES)
    if args.compile or args.compile_only:
        compile_probes()
    if not args.compile_only:
        check_native(native_code())
        print(2*len(SEEDS), 'archived oracle traces passed')
        if not args.archive_only:
            verify()
    verify_snapshot(SOURCES)


if __name__ == '__main__':
    main()
