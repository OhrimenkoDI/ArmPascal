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
WORD = struct.Struct('<I')
D2, D3 = 0x30000000, 0x38000000
MARKER = 0x600D002A

PROGRAM = '''program NamedMemoryProbe;
uses ProbeUnit;
var D3Buffer: array [0..36] of byte; section '.apc.sram_d3';
var Marker: dword;
begin
  Marker := D2Buffer[1] + D3Buffer[3];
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

    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address, size in ((TARGET.flash_base, TARGET.flash_bytes), (TARGET.ram_base, TARGET.ram_bytes),
                          (D2, 0x1000), (D3, 0x1000), (AHB2ENR & ~0xFFF, 0x1000), (0xE000E000, 0x2000)):
        cpu.mem_map(address, size)
    cpu.mem_write(TARGET.flash_base, binary)
    cpu.mem_write(D2, b'\xA5' * 0x1000)
    cpu.mem_write(D3, b'\xA5' * 0x1000)
    cpu.mem_write(AHB2ENR, WORD.pack(0x00000240))
    stack, reset = struct.unpack_from('<II', binary)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    events = []
    completed = []

    def observe(machine, operation, address, width, value, _):
        written = None if operation == UC_MEM_READ else value
        if address == AHB2ENR or D2 <= address < D2 + 0x1000 or D3 <= address < D3 + 0x1000:
            events.append((address, width, written))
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
    return {'clockTrace': events[:3], 'zeroedBytes': 4 * len(expected_clear),
            'namedBufferAccesses': events[35:]}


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
            result = apc.build(source, [unit], out, profile, target=TARGET.name)
        else:
            result = apc.build(project, [], out, profile)
            assert result['legacyProject']['device'] == TARGET.name
        stats = json.loads((out / 'build-statistics.json').read_bytes())
        assert [(r['address'], r['bytes'], r['capacityBytes']) for r in result['additionalRam']] == [
            (D2, 64, 0x48000), (D3, 64, 0x10000)]
        assert result['additionalRam'] == stats['memory']['additionalRam']
        variables = {var['address']: var['bytes'] for var in stats['variables']}
        assert (variables[D2], variables[D3]) == (40, 37)
        sections = {s['name']: s for s in stats['sections']}
        assert all(not sections['.apc.sram_'+domain]['loaded'] for domain in ('d2', 'd3'))
        assert result['flashBytes'] < 10_000
        report[profile] = {**trace(out), 'flashBytes': result['flashBytes'], 'sha256': result['sha256']}
    check_rejections(directory)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print('H743VI Debug and Release: linked D2/D3 SRAM placement and reset/access traces passed')


if __name__ == '__main__':
    main()
