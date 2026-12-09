"""Verify the exact byte window of a legacy Char-to-DWord memcpy on F767."""

import json

from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

import apc
from arm_emulator import execute_target
from audit_aero15t_dtcm_startup import LISTING, LISTING_SHA
from compat.targets import get_target
from run_dma_config import write
from run_f767_goz_uart import EXIT, build_machine
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-char-memcpy'
TARGET = get_target('STM32F767ZI')
NAME, MARKER = 'CharMemcpyProbe', 0x600D0072
DATA = bytes((n * 17 + 3) & 255 for n in range(36))
EXPECTED = [0xA1B2C3D4, *(int.from_bytes(DATA[n:n+4], 'little') for n in range(0,36,4)), 0xC5D6A7B8]
WRITES = '\n  '.join(f'Source[{n}] := {value};' for n, value in enumerate(DATA,1))
READS = '\n  '.join(f'Results[{n}] := Destination[{n}];' for n in range(11))
SOURCE = f'''program CharMemcpyProbe;
var Source:array[0..37] of Char;
    Destination:array[0..10] of DWord;
    Results:array[0..11] of DWord;
begin
  Source[0] := 251;
  {WRITES}
  Source[37] := 252;
  Destination[0] := $A1B2C3D4;
  Destination[10] := $C5D6A7B8;
  memcpy(@Destination[1],@Source[1],4*9);
  {READS}
  Results[11] := $600D0072;
  while true do;
end.
'''


def native_word_window():
    routine = 0x0800F06C
    image = native({'memcpy': (routine, 0x0800F090, ())}, listing=LISTING, checksum=LISTING_SHA)
    machine = build_machine(image)
    source, destination = 0x20000100, 0x20000200
    left, right = (value.to_bytes(4, 'little') for value in (EXPECTED[0], EXPECTED[-1]))
    machine.mem_write(source, bytes([251]) + DATA + bytes([252]))
    machine.mem_write(destination, left + bytes(len(DATA)) + right)
    machine.reg_write(UC_ARM_REG_R0, destination+4)
    machine.reg_write(UC_ARM_REG_R1, source+1)
    machine.reg_write(UC_ARM_REG_R2, len(DATA))
    machine.emu_start(routine|1, EXIT, count=1000)
    assert machine.reg_read(UC_ARM_REG_PC) == EXIT
    output = machine.mem_read(destination, len(DATA)+8)
    return [int.from_bytes(output[n:n+4], 'little') for n in range(0,len(output),4)]


def main():
    directory = WORK / 'inputs'
    directory.mkdir(parents=True, exist_ok=True)
    source = write(directory / f'{NAME}.mpas', SOURCE)
    expected = native_word_window()
    assert expected == EXPECTED, expected
    records = {'nativeListingSha256': LISTING_SHA}
    for profile in ('debug','release'):
        out = WORK / profile
        built = apc.build(source, [], out, profile, target=TARGET.name)
        values, _ = execute_target(out, NAME, 11, MARKER, TARGET)
        assert values == expected, (profile, values)
        records[profile] = {
            'flashBytes': built['flashBytes'], 'sha256': built['sha256'],
            'words': [f'{value:08X}' for value in values],
        }
        print(profile, '36 bytes copied with both destination guards preserved')
    (WORK / 'results.json').write_text(json.dumps(records,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
