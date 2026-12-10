"""Check linked STM32H743 memory areas, reset writes and named Pascal buffers."""

import json
from pathlib import Path
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.frontend import CompatibilityError, translate
from compat.targets import get_target


TARGET = get_target('STM32H743VI')
WORK = apc.ROOT / 'build/h743-sram'
NAME = 'NamedMemoryProbe'
AHB2ENR = 0x580244DC
AHB3ENR, AHB3RSTR = 0x580244D4, 0x5802447C
SDMMC1, SCB_CCR = 0x52007000, 0xE000ED14
SDMMC_LIBRARY = ('sdmmc-registers-h743',)
WORD = struct.Struct('<I')
D2, D3 = 0x30000000, 0x38000000
MARKER = 0x600D002A
AXI_SECTION_BYTES = 544 + 4 * 35200

PROGRAM = '''program NamedMemoryProbe;
uses ProbeUnit;
type TRecordData = array[0..35199] of byte;
     TRecordRing = array[0..3] of TRecordData;
var D3Buffer: array [0..36] of byte; section '.apc.sram_d3';
var AXITail: array[0..16] of byte; section '.apc.sram_axi';
var AXISector: array[0..511] of byte; section '.apc.sram_axi';
var AXIRing: TRecordRing; section '.apc.sram_axi';
var Marker: dword;
begin
  Marker := D2Buffer[1] + D3Buffer[3] + AXITail[0] + AXISector[511] + AXIRing[3][35199];
  AXITail[0] := 7;
  AXISector[511] := 11;
  AXIRing[0][0] := 19;
  AXIRing[3][35199] := 23;
  SDMMC1EN_RCC_AHB3ENR_bit := 1;
  SDMMC1RST_bit := 1;
  SDMMC1RST_bit := 0;
  MODE40_GPIOD_MODER_bit := 0;
  PUPD40_GPIOD_PUPDR_bit := 1;
  SDMMC1_IDMABASE0R := System.PtrUInt(@AXISector);
  SDMMC1_ICR := $100;
  if DC_bit = 0 then if SDMMC1_STAR = $80 then
    Marker := Marker + SDMMC1_RESP1R;
  D2Buffer[2] := 17;
  D3Buffer[4] := 25;
  if (dword(@D2Buffer)=0x30000000) and (dword(@D3Buffer)=0x38000000) then
    StoreMarker(Marker, $600D0000 + Marker + D2Buffer[2] + D3Buffer[4]);
  while true do;
end.
'''
UNIT = '''unit ProbeUnit;
interface
var D2Buffer: array [0..39] of byte; section '.apc.sram_d2';
procedure StoreMarker(var Dest: dword; Value: dword);
implementation
procedure StoreMarker(var Dest: dword; Value: dword);
begin Dest := Value; end;
end.
'''


def write(path, source):
    path.write_bytes(source.replace('\n', '\r\n').encode('ascii'))
    return path


def trace(output):
    binary = (output / (NAME + '.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0], 16) for line in (output / (NAME + '.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    def locate(suffix):
        return next(value for name, value in symbols.items() if name.endswith(suffix))

    assert locate('$$_D2BUFFER') == D2
    assert locate('$$_D3BUFFER') == D3
    marker = locate('$$_MARKER')
    tail, sector, ring = (locate('$$_AXI'+kind) for kind in ('TAIL','SECTOR','RING'))
    axi_start, axi_end = symbols['__apc_axi_start'], symbols['__apc_axi_end']
    assert symbols['_edata'] <= axi_start < axi_end <= symbols['_bss_start'] <= marker
    assert tail % 32 == sector % 32 == ring % 32 == 0
    ranges = sorted((address, address + size) for address, size in ((tail, 17), (sector, 512), (ring, 4*35200)))
    assert all(left[1] <= right[0] for left, right in zip(ranges, ranges[1:]))
    assert axi_end - axi_start == AXI_SECTION_BYTES

    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address, size in ((TARGET.flash_base, TARGET.flash_bytes), (TARGET.ram_base, TARGET.ram_bytes),
                          (D2, 0x1000), (D3, 0x1000), (0x58020000, 0x5000),
                          (SDMMC1, 0x1000), (0xE000E000, 0x2000)):
        cpu.mem_map(address, size)
    cpu.mem_write(TARGET.flash_base, binary)
    cpu.mem_write(axi_start, b'\xA5' * (axi_end - axi_start))
    cpu.mem_write(D2, b'\xA5' * 0x1000)
    cpu.mem_write(D3, b'\xA5' * 0x1000)
    cpu.mem_write(AHB2ENR, WORD.pack(0x00000240))
    cpu.mem_write(AHB3ENR, WORD.pack(0x80))
    cpu.mem_write(AHB3RSTR, WORD.pack(0x20))
    cpu.mem_write(0x58020C00, WORD.pack(0xFFFFFFFF))
    cpu.mem_write(SDMMC1 + 0x34, WORD.pack(0x80))
    cpu.mem_write(SDMMC1 + 0x14, WORD.pack(0))
    stack, reset = struct.unpack_from('<II', binary)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    events, sdmmc_events = [], []
    completed = []

    def observe(machine, operation, address, width, value, _):
        written = None if operation == UC_MEM_READ else value
        if address == AHB2ENR or D2 <= address < D2 + 0x1000 or D3 <= address < D3 + 0x1000:
            events.append((address, width, written))
        if SDMMC1 <= address < SDMMC1 + 0x100 or address in (AHB3ENR, AHB3RSTR, SCB_CCR):
            sdmmc_events.append((address, width, written))
        if address == marker and written == MARKER:
            completed.append(written)
            machine.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_WRITE | UC_HOOK_MEM_READ, observe)
    cpu.emu_start(reset, 0, count=500_000)
    assert completed == [MARKER]
    assert events[:3] == [(AHB2ENR, 4, None), (AHB2ENR, 4, 0xE0000240), (AHB2ENR, 4, None)], events
    expected_clear = [(base + i, 4, 0) for base in (D2, D3) for i in range(0, 64, 4)]
    assert events[3:35] == expected_clear, events
    assert cpu.mem_read(D2 + 1, 2) == bytes((0, 17))
    assert cpu.mem_read(D3 + 3, 2) == bytes((0, 25))
    assert cpu.mem_read(D2 + 64, 1) == cpu.mem_read(D3 + 64, 1) == b'\xA5'
    assert bytes(cpu.mem_read(tail, 17)) == bytes([7] + [0] * 16)
    assert bytes(cpu.mem_read(sector, 512)) == bytes([0] * 511 + [11])
    assert bytes(cpu.mem_read(ring, 4 * 35200)) == b'\x13' + bytes(4 * 35200 - 2) + b'\x17'
    assert sdmmc_events == [
        (AHB3ENR, 4, None), (AHB3ENR, 4, 0x10080), (AHB3ENR, 4, None),
        (AHB3RSTR, 4, None), (AHB3RSTR, 4, 0x10020), (AHB3RSTR, 4, None), (AHB3RSTR, 4, 0x20),
        (SDMMC1 + 0x58, 4, sector), (SDMMC1 + 0x38, 4, 0x100),
        (SCB_CCR, 4, None), (SDMMC1 + 0x34, 4, None), (SDMMC1 + 0x14, 4, None),
    ], sdmmc_events
    assert WORD.unpack(cpu.mem_read(0x58020C00, 4))[0] == 0xFFFFFEFF
    assert WORD.unpack(cpu.mem_read(0x58020C0C, 4))[0] == 0x100
    return {'clockTrace': events[:3], 'zeroedBytes': 4 * len(expected_clear),
            'namedBufferAccesses': events[35:], 'axiSector': sector, 'axiTail': tail,
            'sdmmcRegisterTrace': sdmmc_events, 'axiRing': ring}


def check_rejections(directory):
    declaration = "var Buffer: dword; section '.apc.sram_d2';"
    for fragment, target in ((declaration, 'STM32F767ZI'),
                             (declaration.replace('dword;', 'dword = 17;'), TARGET.name)):
        try:
            translate('program Rejected; '+fragment+' begin end.', target=target)
        except CompatibilityError as error:
            assert error.code == 'RAM001'
        else:
            raise AssertionError('Invalid SRAM placement accepted')
    overflow = write(directory / 'Overflow.mpas', '''program Overflow;
var Buffer: array [0..65536] of byte; section '.apc.sram_d3';
begin Buffer[65536] := 1; while true do; end.
''')
    try:
        apc.build(overflow, [], WORK / 'overflow', 'debug', target=TARGET.name)
    except RuntimeError as error:
        assert 'apc_ram_d3' in str(error) and 'overflow' in str(error), error
    else:
        raise AssertionError('Oversized D3 allocation linked')
    axi_overflow = write(directory / 'OverflowAXI.mpas', '''program OverflowAXI;
var Buffer: array [0..524287] of byte; section '.apc.sram_axi';
begin Buffer[524287] := 1; while true do; end.
''')
    try:
        apc.build(axi_overflow, [], WORK / 'overflow-axi', 'debug', target=TARGET.name)
    except RuntimeError as error:
        assert 'ram' in str(error) and 'overflow' in str(error), error
    else:
        raise AssertionError('Oversized shared AXI allocation linked')


def main():
    directory = WORK / 'inputs'
    directory.mkdir(parents=True, exist_ok=True)
    source = write(directory / (NAME + '.mpas'), PROGRAM)
    unit = write(directory / 'ProbeUnit.mpas', UNIT)
    project = write(directory / (NAME + '.mppar'), f'''[DEVICE]
Name={TARGET.name}
Clock=64000000
[FILES]
File0={source.name}
File1={unit.name}
''')
    report = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        if profile == 'debug':
            result = apc.build(source, [unit], out, profile, target=TARGET.name, libraries=SDMMC_LIBRARY)
        else:
            result = apc.build(project, [], out, profile, libraries=SDMMC_LIBRARY)
            assert result['legacyProject']['device'] == TARGET.name
        stats = json.loads((out / 'build-statistics.json').read_bytes())
        assert [(r['address'], r['bytes'], r['capacityBytes']) for r in result['additionalRam']] == [
            (D2, 64, 0x48000), (D3, 64, 0x10000)]
        assert result['additionalRam'] == stats['memory']['additionalRam']
        variables = {var['address']: var['bytes'] for var in stats['variables']}
        assert (variables[D2], variables[D3]) == (40, 37)
        sections = {s['name']: s for s in stats['sections']}
        assert all(not sections['.apc.sram_'+domain]['loaded'] for domain in ('axi', 'd2', 'd3'))
        axi = sections['.apc.sram_axi']
        assert axi['bytes'] == AXI_SECTION_BYTES
        assert axi['address'] + axi['bytes'] <= TARGET.ram_base + result['staticRamBytes']
        assert result['flashBytes'] < 10_000
        report[profile] = {**trace(out), 'flashBytes': result['flashBytes'], 'sha256': result['sha256']}
    check_rejections(directory)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print('H743VI Debug and Release: linked AXI/D2/D3 SRAM placement and SDMMC1/reset access traces passed')


if __name__ == '__main__':
    main()
