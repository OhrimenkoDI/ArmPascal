"""Compare GOZ-G2T uTranslate's grouped fixed bit operations with archived Thumb."""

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
from run_goz_g2t_manual_stop import RESET_START, RESET_SKIPPED, SEEDS
from test_goz_g2t_manual_stop import SOURCES, TARGET
from test_goz_g2t_translate_flags import ADDRESS, owner_source, source_groups


WORK = apc.ROOT / 'build/goz-g2t-translate-flags'
NAME = 'G2TTranslateFlagsProbe'
GUARD_SET, GUARD_CLEAR = 0x08005646, 0x080061AC
# Native entry, exclusive end of the bytes being audited, and linked probe symbol.
SPANS = {
    'reset': (RESET_START, RESET_SKIPPED, 'PROBERESET'),
    'shutdown': (0x08005860, 0x08005874, 'PROBESHUTDOWN$LONGBOOL'),
    'move': (0x08005CB0, 0x08005CCC, 'PROBEMOVE$BYTE'),
    'output': (0x08005D0A, 0x08005D34, 'PROBEOUTPUT$BYTE'),
    'input': (0x08005F2E, 0x08005F58, 'PROBEINPUT$BYTE'),
    'guard': (0x08005638, GUARD_SET, 'PROBEGUARD$$LONGWORD'),
    'loadpg': (0x08001734, 0x0800173A, 'LOADPG$WORD'),
}
MAIN_STATUS = ADDRESS['MainStatus']
OUT_PROG = ADDRESS['OutProg']


def compile_probes():
    owner = write(WORK/'inputs/uPerf.mpas', owner_source())
    consumer = write(WORK/'inputs/uTranslate.mpas', source_groups())
    source = write(WORK/'inputs'/(NAME+'.mpas'), f'''program {NAME};
uses uTranslate;
begin
  ScopeProbe(1); ProbeReset(); ProbeShutdown(true); ProbeMove(0); ProbeOutput(1); ProbeInput(1);
  LoadPG(0); if ProbeGuard()=1 then ScopeProbe(3); while true do;
end.
''')
    for profile in ('debug', 'release'):
        apc.build(source, [owner, consumer], WORK/profile, profile, target=TARGET)


def native_code():
    data = LISTING.read_bytes()
    assert hashlib.sha256(data).hexdigest() == LISTING_SHA
    source = data.decode('cp1251')
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in
            re.findall(r'^0x([\dA-Fa-f]+)\s+0x([\dA-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)}
    for name,address in ADDRESS.items():
        assert re.search(rf'^0x{address:X}\s+\[4\]\s+_{name}\s*$', source, re.M)
    image = bytearray(0x080061B0-FLASH)
    literals = set()
    for first,last,_ in SPANS.values():
        payload = machine_bytes(rows, first, last)
        image[first-FLASH:last-FLASH] = payload
        for pc in range(first,last,2):
            operation = rows.get(pc, (None,''))[1]
            match = re.fullmatch(r'LDR\s+R\d+,\s*\[PC, #(\d+)\]', operation)
            if match:
                literals.add(((pc+4)&~3) + int(match[1]))
    for addr in literals:
        literal = machine_bytes(rows, addr, addr+4)
        assert struct.unpack('<I',literal)[0] in ADDRESS.values(), (hex(addr), rows[addr])
        image[addr-FLASH:addr-FLASH+4] = literal
    load_start,load_end,_ = SPANS['loadpg']
    assert image[load_start-FLASH:load_end-FLASH] == bytes.fromhex('89 b0 09 b0 70 47')
    return bytes(image)


def seeded_words(seed, ordinal):
    return {address: seed if name == 'MainStatus' else (seed ^ (ordinal*0x10204081 + address)) & 0xFFFFFFFF
            for name,address in ADDRESS.items()}


def observe(image, entry, stop, argument, words):
    cpu = build_machine(image)
    cpu.reg_write(UC_ARM_REG_R0, argument)
    for addr,value in words.items():
        store(cpu, addr, value)
    before, after = min(words)-4, max(words)+4
    store(cpu, before, 0xCC770011)
    store(cpu, after, 0x3377FF00)
    trace = []

    def flag(machine, access, addr, width, value, _):
        if access == UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(addr,width), 'little')
        trace.append(('read' if access == UC_MEM_READ else 'write',addr,width,value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, flag, begin=before, end=after+3)
    cpu.emu_start(entry|1, stop, count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == SP
    assert load(cpu,before) == 0xCC770011 and load(cpu,after) == 0x3377FF00
    return trace, {address:load(cpu,address) for address in words}, cpu.reg_read(UC_ARM_REG_R0)


def expected(operation, argument, original):
    words = original.copy()
    trace = []

    def read(address):
        value = words[address]
        trace.append(('read',address,4,value))
        return value

    def put(address, value):
        trace.append(('write',address,4,value))
        words[address] = value

    def bit(address, pos, enabled):
        put(address, (read(address) & ~(1<<pos)) | (int(enabled)<<pos))

    if operation == 'reset':
        if read(MAIN_STATUS)&1:
            bit(MAIN_STATUS,0,False)
            for pos in (6,8,9,10,11,5,13,21,29,16,17):
                bit(OUT_PROG,pos,False)
    elif operation == 'shutdown':
        bit(OUT_PROG,3,False)
        bit(OUT_PROG,2,False)
    elif operation == 'guard':
        read(MAIN_STATUS)
    elif operation != 'loadpg':
        pos = {'move':22, 'output':21, 'input':20}[operation]
        bit(MAIN_STATUS,pos,argument == 1)
        if argument == 1 and operation in ('input','output'):
            source, mask, user = ('InpPhys','InpMask','InpUser') if operation == 'input' else ('OutProg','OutMask','OutUser')
            put(ADDRESS[mask],0)
            put(ADDRESS[user],read(ADDRESS[source]))
    return trace, words


def cases():
    arguments = {'move':(0,1,2,255), 'output':(0,1,2,255), 'input':(0,1,2,255),
                 'shutdown':(1,), 'loadpg':(0,1,2,3,4,10,11,65535)}
    for ordinal,(operation,seed) in enumerate(itertools.product(SPANS, SEEDS),1):
        for argument in arguments.get(operation,(0,)):
            yield operation, argument, seeded_words(seed,ordinal)


def check_native(native):
    for count,(operation,argument,words) in enumerate(cases(),1):
        start, stop, _ = SPANS[operation]
        if operation == 'guard' and not words[MAIN_STATUS] & (1<<22):
            stop = GUARD_CLEAR
        elif operation == 'loadpg':
            stop = EXIT
        actual = observe(native,start,stop,argument,words)[:2]
        assert actual == expected(operation,argument,words), (operation,argument,actual)
    print(count, 'archived full RAM traces passed', flush=True)


def verify():
    for profile in ('debug','release'):
        folder = WORK/profile
        image = (folder/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(folder/(NAME+'.symbols.txt'))
        for count,(operation,argument,words) in enumerate(cases(),1):
            symbol = symbols[f'UTRANSLATE_$$_{SPANS[operation][2]}']
            trace,end,result = observe(image,symbol,EXIT,argument,words)
            if operation == 'guard':
                assert result == (words[MAIN_STATUS]>>22)&1
            assert (trace,end) == expected(operation,argument,words), (profile,operation,argument,trace,end)
        print(profile,count,'matching full RAM traces. SHA-256',hashlib.sha256(image).hexdigest(),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--compile', action='store_true', help='Compile both probes and verify all traces')
    options.add_argument('--compile-only', action='store_true', help='Compile both probes only')
    options.add_argument('--archive-only', action='store_true', help='Verify stored Thumb code only')
    args = parser.parse_args()
    verify_snapshot(SOURCES)
    if args.compile or args.compile_only:
        compile_probes()
    if not args.compile_only:
        check_native(native_code())
        if not args.archive_only:
            verify()
    verify_snapshot(SOURCES)


if __name__ == '__main__':
    main()
