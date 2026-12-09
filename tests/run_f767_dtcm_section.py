"""Check linked F767 DTCM storage and its reset writes on generated ARM code."""

import json
import struct

from unicorn import UC_HOOK_MEM_WRITE

import apc
from compat.frontend import CompatibilityError, translate
from run_dma_config import write
from run_f767_goz_uart import build_machine, read_symbols, store


TARGET = 'STM32F767ZI'
WORK = apc.ROOT / 'build/f767-dtcm-section'
NAME = 'NamedDtcmProbe'
BASE, ABSOLUTE, GUARD, MARKER = 0x20000000, 0x2000F004, 0xA6B7C8D9, 0x600D0073
UNIT = '''unit DtcmData;
var Buffer: array[0..39] of Byte; section '.apc.sram_dtcm';
implementation
end.
'''
PROGRAM = '''program NamedDtcmProbe;
uses DtcmData;
var Results: array[0..3] of DWord;
    LegacyAbsolute: DWord; absolute 0x2000F004;
begin
  Results[0] := Buffer[1] + Buffer[39];
  Buffer[2] := 17;
  Results[1] := DWord(@Buffer);
  Results[2] := LegacyAbsolute;
  Results[3] := $600D0073;
  while true do;
end.
'''


def verify_machine(out):
    binary = (out / (NAME + '.bin')).read_bytes()
    symbols = read_symbols(out / (NAME + '.symbols.txt'))
    assert symbols['U_$DTCMDATA_$$_BUFFER'] == BASE
    results, = (value for name,value in symbols.items() if name.endswith('_$$_RESULTS'))
    cpu = build_machine(binary)
    cpu.mem_write(BASE, bytes([0xA5])*128)
    store(cpu, ABSOLUTE, GUARD)
    writes = []

    def observe(machine, _operation, address, width, value, _context):
        if BASE <= address < BASE + 128:
            writes.append((address,width,value))
        if address == results+12 and value == MARKER:
            machine.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_WRITE, observe)
    _, reset = struct.unpack_from('<II', binary)
    cpu.emu_start(reset, 0, count=500000)
    assert struct.unpack('<4I', cpu.mem_read(results, 16)) == (0, BASE, GUARD, MARKER)
    assert writes == [(BASE+offset,4,0) for offset in range(0,64,4)] + [(BASE+2,1,17)]
    assert cpu.mem_read(BASE+64,1) == bytes([0xA5])
    return writes


def main():
    directory = WORK / 'inputs'
    directory.mkdir(parents=True, exist_ok=True)
    source = write(directory / (NAME + '.mpas'), PROGRAM)
    unit = write(directory / 'DtcmData.mpas', UNIT)
    report = {}
    for profile in ('debug','release'):
        out = WORK / profile
        result = apc.build(source, [unit], out, profile, target=TARGET)
        assert result['additionalRam'] == [
            {'name':'DTCM RAM', 'address':BASE, 'bytes':64, 'capacityBytes':0xF000},
        ]
        stats = json.loads((out / 'build-statistics.json').read_bytes())
        assert stats['memory']['additionalRam'] == result['additionalRam']
        section, = (item for item in stats['sections'] if item['name'] == '.apc.sram_dtcm')
        assert not section['loaded']
        report[profile] = {'flashBytes':result['flashBytes'], 'sha256':result['sha256'],
                           'memory':result['additionalRam'], 'writes':verify_machine(out)}
    invalid = (
        (TARGET, "procedure P; var B:DWord; section '.apc.sram_dtcm'; begin end;"),
        (TARGET, "var B:DWord=1; section '.apc.sram_dtcm';"),
        ('STM32H743VI', "var B:DWord; section '.apc.sram_dtcm';"),
        ('STM32H723ZG', "var B:DWord; section '.apc.sram_dtcm';"),
    )
    for target, fragment in invalid:
        try:
            translate('program Rejected; '+fragment+' begin end.',target=target)
        except CompatibilityError as error:
            assert error.code == 'RAM001', error
        else:
            raise AssertionError((target,fragment))
    (WORK / 'results.json').write_text(json.dumps(report,indent=2)+'\n', encoding='utf-8')
    print('F767 Debug and Release: linked DTCM placement, zeroing and absolute guard passed')


if __name__ == '__main__':
    main()
