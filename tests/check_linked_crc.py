"""Check the isolated H743 CalcCRC32 machine code against zlib, without reset or MMIO."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
from check_h743_regions import read_elf, require
from emulator_version import engine_info
from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB, UC_PROT_EXEC, UC_PROT_READ,
                     UC_PROT_WRITE)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7)

BASE = ROOT/'build/roket-1511/source'
MANIFEST = 'e853571482320aef4855f37433f387f0ba5dc2b0e458aecd0cee4a12a3e2cae1'
SOURCE = '4d219c1d02822d1e5ffef06512ebca3191cfd521e621c1119c58a729cee558df'
HARNESS = """program CheckOneCRC;
uses uCRC32;
var CheckWord: DWord;
begin
  CheckWord:=$FFFFFFFF;
  CalcCRC32(65, CheckWord);
  while true do;
end.
"""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def verified_source():
    # Verify just the selected module. Other modules are never read by this test.
    manifest = (BASE/'corpus-manifest.json').read_bytes()
    require(sha(manifest) == MANIFEST, 'Wrong input manifest')
    entry, = [f for f in json.loads(manifest)['files'] if f['path'] == 'Libs/uCRC32.mpas']
    path = BASE/entry['path']
    require(path.resolve().is_relative_to(BASE.resolve()), 'Unexpected CRC path')
    data = path.read_bytes()
    require(sha(data) == entry['sha256'] == SOURCE, 'CRC unit changed')
    return data


def prepare(work, source):
    import apc
    harness = work/'CheckOneCRC.mpas'
    unit = work/'uCRC32.mpas'
    unit.write_bytes(source)
    require(sha(unit.read_bytes()) == SOURCE, 'CRC staging mismatch')
    harness.write_bytes(HARNESS.replace('\n', '\r\n').encode('ascii'))
    files = []
    for mode in ('debug', 'release'):
        out = work/mode
        apc.build(harness, [unit], out, mode, target='STM32H743VI')
        files.append(out/'CheckOneCRC.elf')
    return files


FLASH, FLASH_END = 0x08000000, 0x08200000
RAM = 0x24000000
STATE, SP = RAM+32, RAM+4096
STOP = FLASH_END-4
WORD = struct.Struct('<I')
XOR = 0xFFFFFFFF
# Hash the reviewed leaf instructions, excluding only the relocated table pointer.
# Changing compiler code generation requires inspection before execution.
KNOWN = {
    'debug': '0487f07e7a57691076db7049deb8015ff0b8a601cf7132cd2bf9750f03b34701',
    'release': '2cc3ea18475044d6bb3093e6d8bbacd4b575d3dd6ace1d5e1f2ef797ac636223',
}
TABLE = b''.join(WORD.pack(zlib.crc32(bytes([k]), XOR) ^ XOR) for k in range(256))


def extract(data, image, mode):
    _, sections, symbols, loads = read_elf(data)
    text, = [s for s in sections if s.name == '.text']
    require(text.start == FLASH and text.kind == 1 and text.flags == 6, 'Expected Flash text')

    def fragment(name, thumb):
        symbol, = [s for s in symbols if s.name == name]
        start = symbol.start & ~1
        end = start+symbol.size
        require(symbol.index == text.index and symbol.start % 2 == thumb and start % 4 == 0,
                'Invalid symbol '+name)
        require(FLASH <= start < end <= min(STOP, text.start+text.size), 'Fragment outside Flash')
        offset = text.payload+start-FLASH
        owner, = [p for p in loads if p[2] <= start and end <= p[2]+p[4]]
        require(owner[2] == owner[3] and offset == owner[1]+start-owner[2], 'Invalid Flash mapping')
        chunk = data[offset:offset+symbol.size]
        require(len(chunk) == symbol.size and chunk == image[start-FLASH:end-FLASH], 'ELF/BIN mismatch')
        return start, chunk

    start, body = fragment('UCRC32_$$_CALCCRC32$BYTE$LONGWORD', True)
    table, contents = fragment('TC_$UCRC32_$$_CRC32TABLE', False)
    require(contents == TABLE, 'Unexpected CRC table')
    require(start+len(body) <= table or table+len(TABLE) <= start, 'Table overlaps code')
    require(body[-4:] == WORD.pack(table), 'Unexpected CRC relocation')
    require(sha(body[:-4]) == KNOWN.get(mode), 'Unreviewed CalcCRC32 instruction stream')
    return start, body, table


def isolate(path):
    data = path.read_bytes()
    image = path.with_suffix('.bin').read_bytes()
    start, body, table = extract(data, image, path.parent.name)
    literal = start+len(body)-4
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    # No reset vector, startup, application code, application data or MMIO mapped.
    pages = {}
    for address, chunk, execute in ((start, body, True), (table, TABLE, False)):
        for page in range(address & ~4095, address+len(chunk), 4096):
            pages[page] = pages.get(page, UC_PROT_READ) | (UC_PROT_EXEC if execute else 0)
    for page, permissions in pages.items():
        cpu.mem_map(page, 4096, permissions)
    cpu.mem_write(start, body)
    cpu.mem_write(table, TABLE)
    cpu.mem_map(RAM, 4096, UC_PROT_READ | UC_PROT_WRITE)
    cpu.mem_write(RAM, b'\xA5'*4096)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    violations = []
    touched = set()
    observed = []
    expected_read = None
    instructions = 0

    def execute(machine, pc, width, _):
        nonlocal instructions
        if not (start <= pc < pc+width <= literal):
            violations.append(('instruction', pc, width))
            machine.emu_stop()
        instructions += 1

    def access(machine, op, address, width, value, _):
        if SP-64 <= address < address+width <= SP:
            return
        if address == STATE and width == 4:
            if op != UC_MEM_READ:
                observed.append('write')
            return
        if op == UC_MEM_READ and width == 4 and address == literal:
            return
        if op == UC_MEM_READ and width == 4 and address == expected_read:
            touched.add((address-table)//4)
            observed.append('table')
            return
        violations.append(('data', op, address, width))
        machine.emu_stop()

    cpu.hook_add(UC_HOOK_CODE, execute)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, access)
    calls = 0

    def crc(data, seed=0):
        nonlocal expected_read, calls
        cpu.mem_write(STATE, WORD.pack(seed ^ XOR))
        actual = previous = seed
        for b in data:
            expected_read = table+4*((previous ^ XOR ^ b) & 255)
            observed.clear()
            for reg, value in ((UC_ARM_REG_SP, SP), (UC_ARM_REG_LR, STOP | 1),
                               (UC_ARM_REG_R0, b), (UC_ARM_REG_R1, STATE)):
                cpu.reg_write(reg, value)
            cpu.emu_start(start | 1, STOP, count=64)
            require(not violations, f'Outside permitted ranges: {violations}')
            require(cpu.reg_read(UC_ARM_REG_PC) == STOP and cpu.reg_read(UC_ARM_REG_SP) == SP,
                    'CRC return or stack mismatch')
            require(observed == ['table', 'write'], 'Wrong data access count')
            previous = zlib.crc32(bytes([b]), previous)
            actual = WORD.unpack(cpu.mem_read(STATE, 4))[0] ^ XOR
            require(actual == previous, f'CRC mismatch on call {calls+1}')
            calls += 1
        require(actual == zlib.crc32(data, seed), 'Whole-message CRC mismatch')
        return f'{actual:08X}'

    check = crc(b'123456789')
    ascending = crc(bytes(range(256)))
    require(check == 'CBF43926' and ascending == '29058C73', 'Incorrect reference CRC')
    seeded = crc(bytes(reversed(range(256))), 0x12345678)
    for byte in range(256):
        crc(bytes([byte]))
    require(touched == set(range(256)), 'Table coverage incomplete')
    require(all(not (perm & UC_PROT_WRITE) for lo, hi, perm in cpu.mem_regions()
                if lo >= FLASH and hi < FLASH_END),
            'Writable Flash region')
    return dict(elf=str(path), elfSha256=sha(data), binSha256=sha(image), begin=hex(start),
                codeBytes=len(body)-4, codeSha256=sha(body[:-4]), table=hex(table), tableSha256=sha(TABLE),
                calls=calls, instructions=instructions, entriesRead=len(touched),
                check=check, ascending=ascending, seededDescending=seeded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--elf', type=Path, action='append', help='Already linked H743 ELF under build/')
    args = parser.parse_args()
    source = verified_source()
    engine = engine_info()
    work = Path(tempfile.mkdtemp(prefix='linked-crc-', dir=ROOT/'build'))
    print(work, flush=True)
    paths = args.elf or prepare(work, source)
    results = []
    for path in paths:
        path = path.resolve()
        require(path.is_relative_to(ROOT/'build') and path.suffix == '.elf' and
                path.with_suffix('.bin').resolve().parent == path.parent, 'Expected local build')
        require(path.parent.name in KNOWN, 'Expected debug/ or release/ directory')
        result = isolate(path)
        print(result, flush=True)
        results.append(result)
    require(verified_source() == source, 'CRC input changed')
    report = dict(sourceSha256=SOURCE, engine=engine, target='STM32H743VI', hardwareTested=False,
                  applicationStarted=False, harnessBuilt=not args.elf, results=results)
    (work/'verified.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
