"""Compare GOZ-G2T named Word bit accesses with archived Thumb instructions."""

import argparse
import hashlib
import itertools
import re
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

import apc
from compat.corpus import verify_snapshot
from compat.frontend import tokenize
from run_dma_config import write
from run_f767_goz_uart import EXIT, FLASH, SP, build_machine, read_symbols, store
from run_goz_g2t_indexed_word_bit import ARRAY_BYTES, LISTING, LISTING_SHA, SNAPSHOT, TARGET


WORK = apc.ROOT / 'build/goz-g2t-named-word-bit'
NAME = 'NamedWordProbe'
INP, OUT = 0x2000F004, 0x2000F014
NATIVE_BASE = 0x2000A338
READ, WRITE = 0x0800B086, 0x0800B38E
NATIVE_SPANS = {
    READ: (518, 0x0800B098, [0x0800B2B8, 0x0800B2B0], [NATIVE_BASE, INP]),
    WRITE: (588, 0x0800B3A4, [0x0800B570, 0x0800B57C], [OUT, NATIVE_BASE]),
}


def sources():
    original = (SNAPSHOT/'Navi/uCANDrive.mpas').read_bytes().decode('cp1251')
    definitions = re.search(r'\btAllWord\s*=\s*record\b.*?\bend;', original, re.I | re.S)[0]
    declaration = re.search(r'\barUZparam\s*:\s*array\[1\.\.4\]\s+of\s+tAllWord;', original, re.I)[0]
    layout = ' '.join(token.text for token in tokenize(definitions) if token.kind not in ('space','comment'))
    constants = '\n'.join(re.search(rf'^\s*{name}\s*=\s*\d+;', original, re.M)[0].strip()
                          for name in ('swb_OutStageEn', 'swb_CurParamSet', 'cwb_InHibit'))
    owner = write(WORK/'inputs/uCANDrive.mpas', f'''unit uCANDrive;
const {constants}
type {layout}
var {declaration}
function ProbeLocal(): DWord;
implementation
function ProbeLocal(): DWord;
begin
  if arUZparam[1].StatusWord2.swb_CurParamSet=1 then result := 1 else result := 0;
end;
end.
''')
    source = (SNAPSHOT/'uPerf.mpas').read_bytes().decode('cp1251').splitlines()
    read_statement = source[517].split('//')[0].strip()
    write_statement = source[587].split('//')[0].strip()
    assert read_statement == 'InpPhys.4 := arUZparam[1].StatusWord2.swb_OutStageEn;'
    assert re.fullmatch(r'arUZparam\[1\]\.ControlWord2\.cwb_InHibit\s*:= not OutPhys\.5;', write_statement)
    performance = write(WORK/'inputs/uPerf.mpas', f'''unit uPerf;
uses uCANDrive;
var InpPhys : DWord; absolute ${INP:08X};
    OutPhys : DWord; absolute ${OUT:08X};
procedure ProbeRead;
procedure ProbeWrite;
implementation
procedure ProbeRead; begin {read_statement} end;
procedure ProbeWrite; begin {write_statement} end;
end.
''')
    main = write(WORK/'inputs'/(NAME+'.mpas'), f'''program {NAME};
uses uCANDrive, uPerf;
begin ProbeRead(); ProbeWrite(); if ProbeLocal()=1 then ProbeRead(); while true do; end.
''')
    return main, owner, performance


def compile_probes():
    verify_snapshot(SNAPSHOT)
    main, owner, performance = sources()
    for profile in ('debug', 'release'):
        apc.build(main, [owner, performance], WORK/profile, profile, target=TARGET)
    verify_snapshot(SNAPSHOT)


def native_code():
    data = LISTING.read_bytes()
    assert hashlib.sha256(data).hexdigest() == LISTING_SHA
    source = data.decode('cp1251')
    for address, width, symbol in ((NATIVE_BASE, 88, 'arUZparam'), (INP, 4, 'InpPhys'), (OUT, 4, 'OutPhys')):
        assert re.search(rf'^0x{address:X}\s+\[{width}\]\s+_{symbol}\s*$', source, re.M), symbol
    image = bytearray(max(max(literals) for _,_,literals,_ in NATIVE_SPANS.values()) - FLASH + 4)

    def put(address, digits):
        opcode = bytes.fromhex(digits)
        raw = b''.join(opcode[i:i+2][::-1] for i in range(0, len(opcode), 2))
        image[address-FLASH:address-FLASH+len(raw)] = raw

    for entry, (line, stop, literals, values) in NATIVE_SPANS.items():
        span = source[source.index(f';uPerf.mpas, {line} ::'):source.index(f';uPerf.mpas, {line+1} ::')]
        rows = re.findall(r'^0x([\dA-Fa-f]+)\s+0x([\dA-Fa-f]+)\s+([A-Z]+)', span, re.M)
        operations = ['LDR', 'LDR', 'UBFX', 'LDR', 'LDR', 'BFI', 'STR']
        if entry == WRITE:
            operations.insert(3, 'EOR')
        assert [op for _,_,op in rows] == operations
        assert int(rows[0][0], 16) == entry and int(rows[-1][0], 16)+2 == stop
        for address, digits, _ in rows:
            put(int(address, 16), digits)
        for address, value in zip(literals, values):
            digits = re.search(rf'^0x{address:X}\s+0x([\dA-Fa-f]+)', source, re.M)[1]
            put(address, digits)
            assert struct.unpack_from('<I', image, address-FLASH)[0] == value
    return bytes(image)


def observe(image, entry, stop, base, operation, status, control, flags, race=False):
    cpu = build_machine(image)
    sentinel = bytes((7 + i*19) & 255 for i in range(ARRAY_BYTES))
    initial = struct.pack('<HH', control, status) + sentinel[4:]
    cpu.mem_write(base, initial)
    store(cpu, INP, flags)
    store(cpu, OUT, flags)
    trace = []

    def memory(uc, access, addr, width, value, _):
        if access == UC_MEM_READ:
            trace.append(('read', addr, width, int.from_bytes(uc.mem_read(addr, width), 'little')))
        else:
            if addr == base and race:
                uc.mem_write(base+2, struct.pack('<H', 0xCE91))
            trace.append(('write', addr, width, value))

    for address, size in ((base, ARRAY_BYTES), (INP, 4), (OUT, 4)):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory, begin=address, end=address+size-1)
    cpu.emu_start(entry | 1, stop, count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == SP
    native = entry in NATIVE_SPANS
    original_word = control | (status << 16)
    if operation == 'read':
        new_flags = (flags & ~0x10) | ((status & 1) << 4)
        expected = [('read', base, 4, original_word)] if native else [('read', base+2, 2, status)]
        expected += [('read', INP, 4, flags), ('write', INP, 4, new_flags)]
        assert bytes(cpu.mem_read(base, ARRAY_BYTES)) == initial
        result = struct.unpack('<I', cpu.mem_read(INP, 4))[0]
        assert result == new_flags
    elif operation == 'write':
        new_control = (control & ~1) | (1 ^ ((flags >> 5) & 1))
        new_status = 0xCE91 if race and not native else status
        expected = [('read', OUT, 4, flags)]
        if native:
            expected += [('read', base, 4, original_word), ('write', base, 4, new_control | (status << 16))]
        else:
            expected += [('read', base, 2, control), ('write', base, 2, new_control)]
        assert bytes(cpu.mem_read(base, ARRAY_BYTES)) == struct.pack('<HH', new_control, new_status) + initial[4:]
        result = new_control
    else:
        expected = [('read', base+2, 2, status)]
        result = cpu.reg_read(UC_ARM_REG_R0)
        assert result == ((status >> 4) & 1)
        assert bytes(cpu.mem_read(base, ARRAY_BYTES)) == initial
    assert trace == expected, (operation, trace, expected)
    assert bytes(cpu.mem_read(OUT, 4)) == struct.pack('<I', flags)
    return result


def verify():
    native = native_code()
    for profile in ('debug', 'release'):
        folder = WORK/profile
        binary = (folder/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(folder/(NAME+'.symbols.txt'))
        base = symbols['U_$UCANDRIVE_$$_ARUZPARAM']
        read = symbols['UPERF_$$_PROBEREAD']
        write_probe = symbols['UPERF_$$_PROBEWRITE']
        local = symbols['UCANDRIVE_$$_PROBELOCAL$$LONGWORD']
        assert 0x20020000 <= base <= 0x20080000 - ARRAY_BYTES
        statuses = (0, 1, 0x10, 0x11, 0xFFFF, 0xB24E)
        controls = (0, 0xFFFF, 0xA55A, 0x5AA5)
        inputs = (0, 0x10, 0x20, 0xFFFFFFFF)
        for status, control, flags in itertools.product(statuses, controls, inputs):
            expected = observe(native, READ, NATIVE_SPANS[READ][1], NATIVE_BASE, 'read', status, control, flags)
            assert observe(binary, read, EXIT, base, 'read', status, control, flags) == expected
            for race in (False, True):
                expected = observe(native, WRITE, NATIVE_SPANS[WRITE][1], NATIVE_BASE, 'write', status, control, flags, race)
                assert observe(binary, write_probe, EXIT, base, 'write', status, control, flags, race) == expected
        for status in statuses:
            observe(binary, local, EXIT, base, 'local', status, 0x5AA5, 0)
        print(profile, 96, 'reads,', 192, 'writes,', len(statuses), 'same-unit comparisons. SHA-256',
              hashlib.sha256(binary).hexdigest(), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compile', action='store_true', help='Compile both probes before testing')
    parser.add_argument('--compile-only', action='store_true', help='Compile both probes without emulation')
    args = parser.parse_args()
    if args.compile or args.compile_only:
        compile_probes()
    if not args.compile_only:
        verify()


if __name__ == '__main__':
    main()
