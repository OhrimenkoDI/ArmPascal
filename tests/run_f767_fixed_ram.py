"""Exercise F767 absolute DTCM RAM and imported sbit aliases with ARM code."""

import json
import struct

import apc
from compat.absolute_ram import WINDOW_END, WINDOW_START
from compat.frontend import CompatibilityError, translate
from compat.targets import get_target
from run_dma_config import write
from run_systick_legacy import sha
from unicorn import (UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB, Uc)
from unicorn.arm_const import (UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7)


ROOT = apc.ROOT
WORK = ROOT / 'build/f767-fixed-ram'
TARGET = get_target('STM32F767ZI')
NAME = 'FixedRamProbe'
VALUE = 0x11220010
MARKER = 0x600D0F00
EXPECTED = [0x11220010, 0x112A0090, 0x112A, 0xFFFD, 1, MARKER]
WORD = WINDOW_START + 4


def inputs():
    source = write(WORK / 'inputs' / f'{NAME}.mpas', '''program FixedRamProbe;
uses FixedBlock, FixedClient;
var Results: array[0..5] of DWord;
begin
  Results[0] := MainStatus;
  MarkFlags;
  Results[1] := MainStatus;
  Results[2] := StatusHigh;
  SignedWord := -3;
  Results[3] := Word(SignedWord);
  Results[4] := SawFlag;
  Results[5] := $600D0F00;
  while true do;
end.
''')
    owner = write(WORK / 'inputs' / 'FixedBlock.mpas', '''unit FixedBlock;
var MainStatus: DWord; absolute 0x2000F000;
    StatusHigh: Word; absolute $2000F002;
    SignedWord: Integer; absolute $2000F004;
    PrimaryFlag: sbit at MainStatus.7;
    MoreFlags: sbit at MainStatus.19;
implementation
end.
''')
    client = write(WORK / 'inputs' / 'FixedClient.mpas', '''unit FixedClient;
uses FixedBlock;
procedure MarkFlags;
function SawFlag: DWord;
implementation
procedure MarkFlags;
begin
  PrimaryFlag := 1;
  MoreFlags := 1;
end;
function SawFlag: DWord;
var FlagValue: Byte;
begin FlagValue := PrimaryFlag; Result := FlagValue; end;
end.
''')
    return source, [owner, client]


def execute(image, symbols):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(TARGET.flash_base, TARGET.flash_bytes)
    cpu.mem_map(0x20000000, 0x20000)
    cpu.mem_map(TARGET.ram_base, TARGET.ram_bytes)
    cpu.mem_map(0xE000E000, 0x2000)
    data = image.read_bytes()
    cpu.mem_write(TARGET.flash_base, data)
    cpu.mem_write(WINDOW_START, struct.pack('<I', VALUE) + b'\x5a' * (WINDOW_END - WINDOW_START - 4))
    sp, reset = struct.unpack_from('<II', data)
    cpu.reg_write(UC_ARM_REG_SP, sp)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    address, = (value for label, value in symbols.items() if label.endswith('_$$_RESULTS'))
    accesses = []

    def observe(uc, access, addr, size, value, _user):
        operation = 'read' if access == UC_MEM_READ else 'write'
        if operation == 'read':
            value = int.from_bytes(uc.mem_read(addr, size), 'little')
        accesses.append((operation, addr, size, value & ((1 << (size * 8)) - 1)))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe, None, WINDOW_START, WINDOW_END - 1)
    cpu.emu_start(reset, 0, count=10000)
    results = list(struct.unpack('<6I', cpu.mem_read(address, 24)))
    assert results == EXPECTED, results
    assert accesses == [
        ('read', WINDOW_START, 4, VALUE),
        ('read', WINDOW_START, 4, VALUE),
        ('write', WINDOW_START, 4, 0x11220090),
        ('read', WINDOW_START, 4, 0x11220090),
        ('write', WINDOW_START, 4, 0x112A0090),
        ('read', WINDOW_START, 4, 0x112A0090),
        ('read', WINDOW_START + 2, 2, 0x112A),
        ('write', WORD, 2, 0xFFFD),
        ('read', WORD, 2, 0xFFFD),
        ('read', WINDOW_START, 4, 0x112A0090),
    ], accesses
    assert cpu.mem_read(WORD+2, WINDOW_END-WORD-2) == b'\x5a' * (WINDOW_END-WORD-2)
    return results, accesses


def rejections():
    cases = (
        ('outside-window', 'program Bad;var X:DWord;absolute $2000F0F0;begin end.', TARGET.name, 'MP006'),
        ('misaligned', 'program Bad;var X:DWord;absolute $2000F001;begin end.', TARGET.name, 'MP006'),
        ('other-target', 'program Bad;var X:DWord;absolute $2000F000;begin end.', 'STM32F401CC', 'MP006'),
        ('sfr', 'program Bad;var X:DWord;absolute $2000F000;volatile;sfr;begin end.', TARGET.name, 'MP005'),
        ('local', 'program Bad;procedure P;var X:DWord;absolute $2000F000;begin end;begin end.', TARGET.name, 'MP006'),
        ('bit-range', 'program Bad;var X:Word;absolute $2000F000;Flag:sbit at X.16;begin end.', TARGET.name, 'MP022'),
        ('real-bit', 'program Bad;var X:Real;absolute $2000F000;Flag:sbit at X.3;begin end.', TARGET.name, 'MP022'),
        ('non-absolute-bit', 'program Bad;var X:DWord;Flag:sbit at X.3;begin end.', TARGET.name, 'MP022'),
        ('record-wrong-base', 'program Bad;type T=record A:DWord;end;var X:T;absolute $2000F004;begin end.', TARGET.name, 'MP006'),
    )
    errors = {}
    for case, source, target, code in cases:
        try:
            translate(source, target=target)
        except CompatibilityError as err:
            assert err.code == code, (case, str(err))
            errors[case] = str(err)
        else:
            raise AssertionError(f'Unexpected acceptance: {case}')
    return errors


def main():
    source, units = inputs()
    report = {'status': 'passed', 'hardwareTested': False, 'profiles': [], 'negative': rejections(),
              'inputs': {path.name: sha(path) for path in (source, *units)}}
    for profile in ('release', 'debug'):
        folder = WORK / profile
        built = apc.build(source, units, folder, profile, target=TARGET.name)
        image = folder / f'{NAME}.bin'
        assert sha(image) == built['sha256']
        symbols = {parts[2]: int(parts[0], 16)
                   for line in (folder / f'{NAME}.symbols.txt').read_text().splitlines()
                   if len(parts := line.split()) == 3}
        values, accesses = execute(image, symbols)
        generated = (folder / 'generated/FixedBlock.pas').read_text()
        assert 'System.LongWord absolute $2000F000;' in generated
        assert 'System.SmallInt absolute $2000F004;' in generated
        assert 'APCWriteRAMBit($2000F000, 32, 7' in (folder / 'generated/FixedClient.pas').read_text()
        report['profiles'].append({'profile': profile, 'imageSha256': built['sha256'],
                                   'disasmSha256': sha(folder / f'{NAME}.disasm.txt'),
                                   'values': values, 'dtcmAccesses': accesses})
    (ROOT / 'reports/f767-fixed-ram.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print('F767 fixed DTCM, width, overlap and cross-unit sbit checks passed.')


if __name__ == '__main__':
    main()
