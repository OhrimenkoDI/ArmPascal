"""Exercise dot-bit operations on verified F767 fixed DTCM storage."""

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
WORK = ROOT / 'build/f767-fixed-ram-dot-bits'
TARGET = get_target('STM32F767ZI')
NAME = 'FixedDotBits'
FLAGS = WINDOW_START + 4
MARKER = 0x600D0B17

PROGRAM = '''program FixedDotBits;
var State: DWord; absolute 0x2000F000;
    Flags: Word; absolute $2000F004;
    Results: array[0..9] of DWord;

procedure LocalShadow;
var State: Word;
begin
  State := 0;
  State.15 := 1;
  Results[7] := State;
end;

begin
  Results[0] := State.31;
  State.0 := 1;
  State.31 := 1;
  Results[1] := State;
  Results[2] := State.0;
  Results[3] := State.31;
  if Flags.15 = 1 then Results[4] := 77;
  Flags.15 := 0;
  Results[5] := Flags;
  Results[6] := Flags.15;
  LocalShadow;
  Results[8] := State;
  Results[9] := $600D0B17;
  while true do;
end.
'''

EXPECTED = [0, 0xC0000001, 1, 1, 77, 1, 0, 0x8000, 0xC0000001, MARKER]
TRACE = [
    ('read', WINDOW_START, 4, 0x40000000),
    ('read', WINDOW_START, 4, 0x40000000),
    ('write', WINDOW_START, 4, 0x40000001),
    ('read', WINDOW_START, 4, 0x40000001),
    ('write', WINDOW_START, 4, 0xC0000001),
    ('read', WINDOW_START, 4, 0xC0000001),
    ('read', WINDOW_START, 4, 0xC0000001),
    ('read', WINDOW_START, 4, 0xC0000001),
    ('read', FLAGS, 2, 0x8001),
    ('read', FLAGS, 2, 0x8001),
    ('write', FLAGS, 2, 1),
    ('read', FLAGS, 2, 1),
    ('read', FLAGS, 2, 1),
    ('read', WINDOW_START, 4, 0xC0000001),
]


def execute(image, symbols):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(TARGET.flash_base, TARGET.flash_bytes)
    cpu.mem_map(0x20000000, 0x20000)
    cpu.mem_map(TARGET.ram_base, TARGET.ram_bytes)
    cpu.mem_map(0xE000E000, 0x2000)
    data = image.read_bytes()
    cpu.mem_write(TARGET.flash_base, data)
    cpu.mem_write(WINDOW_START, struct.pack('<IH', 0x40000000, 0x8001) + b'\x5a' * (WINDOW_END - FLAGS - 2))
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
    results = list(struct.unpack('<10I', cpu.mem_read(address, 40)))
    assert results == EXPECTED, results
    assert accesses == TRACE, accesses
    assert cpu.mem_read(FLAGS + 2, WINDOW_END - FLAGS - 2) == b'\x5a' * (WINDOW_END - FLAGS - 2)
    return results, accesses


def rejections():
    cases = (
        ('outside-window', 'var X:DWord;absolute $2000F0F0;begin X.0:=1;end.', TARGET.name, 'MP022'),
        ('misaligned', 'var X:DWord;absolute $2000F001;begin X.0:=1;end.', TARGET.name, 'MP006'),
        ('other-target', 'var X:DWord;absolute $2000F000;begin X.0:=1;end.', 'STM32F401CC', 'MP022'),
        ('peripheral', 'var X:DWord;absolute $40000400;volatile;sfr;begin X.0:=1;end.', 'STM32F401CC', 'MP022'),
        ('volatile-dtcm', 'var X:DWord;absolute $2000F000;volatile;begin X.0:=1;end.', TARGET.name, 'MP022'),
        ('word-limit', 'var X:Word;absolute $2000F000;begin X.16:=1;end.', TARGET.name, 'MP022'),
        ('dword-limit', 'var X:DWord;absolute $2000F000;begin X.32:=1;end.', TARGET.name, 'MP022'),
        ('real', 'var X:Real;absolute $2000F000;begin X.0:=1;end.', TARGET.name, 'MP022'),
        ('local-width', 'var X:DWord;absolute $2000F000;procedure P;var X:Word;begin X.31:=1;end;begin P;end.',
         TARGET.name, 'MP022'),
    )
    errors = {}
    for case, body, target, code in cases:
        try:
            translate('program Bad;'+body, target=target)
        except CompatibilityError as err:
            assert err.code == code, (case, str(err))
            if case in ('word-limit', 'dword-limit', 'local-width'):
                assert 'index exceeds the declared storage width' in str(err), err
            errors[case] = str(err)
        else:
            raise AssertionError(f'Unexpected acceptance: {case}')
    return errors


def main():
    source = write(WORK / 'inputs' / f'{NAME}.mpas', PROGRAM)
    report = {'status':'passed', 'hardwareTested':False, 'profiles':[], 'negative':rejections(),
              'inputSha256':sha(source)}
    for profile in ('release', 'debug'):
        folder = WORK / profile
        built = apc.build(source, [], folder, profile, target=TARGET.name)
        image = folder / f'{NAME}.bin'
        assert sha(image) == built['sha256']
        symbols = {parts[2]: int(parts[0], 16)
                   for line in image.with_suffix('.symbols.txt').read_text().splitlines() if len(parts := line.split()) == 3}
        values, accesses = execute(image, symbols)
        generated = (folder / f'generated/{NAME}.pas').read_text()
        assert 'APCWriteRAMBit(System.LongWord(@State), 32, 31' in generated
        assert 'APCWriteRAMBit(System.LongWord(@State), 16, 15' in generated
        report['profiles'].append({'profile':profile, 'imageSha256':built['sha256'],
                                   'disasmSha256':sha(image.with_suffix('.disasm.txt')),
                                   'values':values, 'trace':accesses})
    (ROOT / 'reports/f767-fixed-ram-dot-bits.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print('F767 fixed DTCM dot bits passed on ARM.')


if __name__ == '__main__':
    main()
