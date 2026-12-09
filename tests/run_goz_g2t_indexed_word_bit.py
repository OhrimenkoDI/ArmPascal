"""Compare G2T's archived indexed Word bit write with actual F767 Debug/Release."""

import argparse
import hashlib
import itertools
from pathlib import Path
import re
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP

import apc
from compat.corpus import verify_snapshot
from compat.frontend import tokenize
from run_dma_config import write
from run_f767_goz_uart import EXIT, FLASH, SP, build_machine, read_symbols, store


ROOT = apc.ROOT
WORK = ROOT / 'build/goz-g2t-indexed-word-bit'
SNAPSHOT = ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-G2T'
LISTING = ROOT / 'legacy-snapshots/listings-20261207/GOZ-G2T/G2T.lst'
LISTING_SHA = '9cebe94e59c60c73b8033037ae415f4adb9d91f30dd24c7f29d828693bed2031'
TARGET = 'STM32F767ZI'
NAME = 'IndexedWordProbe'
PROBES = ((1,8),(2,8),(3,0),(4,15))
ORIGINAL_SOURCE = 0x2000F014
ORIGINAL_TARGET = 0x2000A338
NATIVE_START, NATIVE_END = 0x0800B3EC, 0x0800B3FE
RECORD_BYTES, ARRAY_BYTES = 22, 88


def sources():
    original = (SNAPSHOT/'Navi/uCANDrive.mpas').read_bytes().decode('cp1251')
    definitions = re.search(r'\btAllWord\s*=\s*record\b.*?\bend;', original, re.I | re.S)[0]
    declaration = re.search(r'\barUZparam\s*:\s*array\[1\.\.4\]\s+of\s+tAllWord;', original, re.I)[0]
    layout = ' '.join(token.text for token in tokenize(definitions) if token.kind not in ('space','comment'))
    owner = write(WORK/'inputs/uCANDrive.mpas', 'unit uCANDrive; type '+layout+
                  ' var '+declaration+' implementation end.')
    real_assignment = (SNAPSHOT/'uPerf.mpas').read_bytes().decode('cp1251').splitlines()[593]
    assert re.search(r'arUZparam\[1\]\.ControlWord2\.8\s*:= OutPhys\.4;', real_assignment)
    interface = '\n'.join(f'procedure SetBit{index};' for index,_ in PROBES)
    bodies = '\n'.join(f'''procedure SetBit{index};
begin arUZparam[{index}].ControlWord2.{bit} := OutPhys.4; end;''' for index,bit in PROBES)
    application = write(WORK/'inputs/uPerf.mpas', f'''unit uPerf;
uses uCANDrive;
var OutPhys : DWord; absolute ${ORIGINAL_SOURCE:08X};
{interface}
implementation
{bodies}
end.
''')
    calls = ' '.join(f'SetBit{index}();' for index,_ in PROBES)
    main = write(WORK/'inputs'/(NAME+'.mpas'),
                 f'program {NAME}; uses uPerf; begin {calls} while true do; end.')
    return main, owner, application


def compile_probes():
    verify_snapshot(SNAPSHOT)
    main, owner, application = sources()
    for profile in ('debug','release'):
        apc.build(main,[owner,application],WORK/profile,profile,target=TARGET)
    verify_snapshot(SNAPSHOT)


def native_code():
    data = LISTING.read_bytes()
    assert hashlib.sha256(data).hexdigest() == LISTING_SHA
    source = data.decode('cp1251')
    assert re.search(r'^0x2000A338\s+\[88\]\s+_arUZparam\s*$', source, re.M)
    assert re.search(r'^0x2000F014\s+\[4\]\s+_OutPhys\s*$', source, re.M)
    span = source[source.index(';uPerf.mpas, 594 ::'):source.index(';uPerf.mpas, 596 ::')]
    literal_addresses = (0x0800B570,0x0800B57C)
    image = bytearray(literal_addresses[-1] - FLASH + 4)

    def put(address, digits):
        opcode = bytes.fromhex(digits)
        raw = b''.join(opcode[i:i+2][::-1] for i in range(0,len(opcode),2))
        image[address-FLASH:address-FLASH+len(raw)] = raw

    rows = re.findall(r'^0x([\dA-Fa-f]+)\s+0x([\dA-Fa-f]+)\s+([A-Z]+)', span, re.M)
    assert [op for _,_,op in rows] == ['LDR','LDR','UBFX','LDR','LDR','BFI','STR']
    assert int(rows[0][0],16) == NATIVE_START and int(rows[-1][0],16)+2 == NATIVE_END
    for address,digits,_ in rows:
        put(int(address,16),digits)
    for address in literal_addresses:
        digits = re.search(rf'^0x{address:X}\s+0x([\dA-Fa-f]+)', source, re.M)[1]
        put(address,digits)
    assert struct.unpack_from('<I',image,literal_addresses[0]-FLASH)[0] == ORIGINAL_SOURCE
    assert struct.unpack_from('<I',image,literal_addresses[1]-FLASH)[0] == ORIGINAL_TARGET
    return bytes(image)


def observe(image, entry, stop, base, index, bit, flags, old, interrupt_status):
    cpu = build_machine(image)
    target = base + (index - 1)*RECORD_BYTES
    start = base - 4
    sentinel = bytes((7 + i*19) & 255 for i in range(ARRAY_BYTES + 8))
    offset=target-start
    initial=sentinel[:offset]+struct.pack('<HH',old,0x5FA7)+sentinel[offset+4:]
    cpu.mem_write(start,initial)
    store(cpu, ORIGINAL_SOURCE, flags)
    trace = []

    def memory(uc, access, addr, width, value, _):
        if access == UC_MEM_READ:
            trace.append(('read',addr,width,int.from_bytes(uc.mem_read(addr,width),'little')))
        else:
            if addr == target and interrupt_status:
                uc.mem_write(target+2,struct.pack('<H',0xCE91))
            trace.append(('write',addr,width,value))

    for first,last in ((ORIGINAL_SOURCE,ORIGINAL_SOURCE+3),(start,start+len(initial)-1)):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory, begin=first, end=last)
    cpu.emu_start(entry | 1,stop,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == SP
    changed = (old & ~(1 << bit)) | (((flags >> 4) & 1) << bit)
    native = entry == NATIVE_START
    width = 4 if native else 2
    preserved = 0x5FA7 if native or not interrupt_status else 0xCE91
    expected = initial[:offset]+struct.pack('<HH',changed,preserved)+initial[offset+4:]
    assert bytes(cpu.mem_read(start,len(initial))) == expected
    assert trace == [('read',ORIGINAL_SOURCE,4,flags),
                     ('read',target,width,old | (0x5FA7 << 16) if native else old),
                     ('write',target,width,changed | (0x5FA7 << 16) if native else changed)], trace
    return changed, preserved


def verify():
    native = native_code()
    for profile in ('debug','release'):
        folder = WORK/profile
        binary = (folder/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(folder/(NAME+'.symbols.txt'))
        base = symbols['U_$UCANDRIVE_$$_ARUZPARAM']
        assert 0x20020000 <= base < 0x20020000 + 0x60000 - ARRAY_BYTES
        assert symbols.get('U_$UPERF_$$_OUTPHYS',ORIGINAL_SOURCE) == ORIGINAL_SOURCE
        cases = itertools.product(PROBES,(0,0x10,0xFFFFFFFF,0xFFFFFFEF),(0,0xFFFF,0x1234,0x8101),(False,True))
        for count, ((index,bit),flags,old,race) in enumerate(cases,1):
            actual = observe(binary,symbols[f'UPERF_$$_SETBIT{index}'],EXIT,base,index,bit,flags,old,race)
            if (index,bit) == (1,8):
                historical = observe(native,NATIVE_START,NATIVE_END,ORIGINAL_TARGET,index,bit,flags,old,race)
                assert actual[0] == historical[0]
                assert (actual[1] != historical[1]) == race
        print(profile,count,'complete machine traces passed, SHA-256',hashlib.sha256(binary).hexdigest(),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compile',action='store_true',help='Compile complete Debug and Release probes')
    args = parser.parse_args()
    if args.compile:
        compile_probes()
    verify()


if __name__ == '__main__':
    main()
