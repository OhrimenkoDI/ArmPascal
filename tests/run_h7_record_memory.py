"""Verify byte fill traces and imported Real constants on Cortex-M7."""

import json

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

import apc
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_goz_f401_full import adxl
from run_record_layout import observe


WORK = apc.ROOT / 'build/h7-record-constants-and-memset'
MARKER = 0x600D0071
UNIT = """unit ProbeQuaternion;
type TQuaternion = record W, X, Y, Z: Real; end;
implementation
end.
"""
PROGRAM = """program H7RecordMemory;
uses ProbeQuaternion;
const QBase: TQuaternion = (0.0, -0.707106781, -0.707106781, 0.0);
      QFlay: TQuaternion = (0.5, 0.5, 0.5, -0.5);
var Results: array[0..9] of DWord;
    Buf: array[0..6] of Byte;
begin
  Results[0] := SizeOf(QBase);
  memcpy(@Results[1], @QBase, SizeOf(QBase));
  memcpy(@Results[5], @QFlay, SizeOf(QFlay));
  memset(^Byte(@Buf), $A5, SizeOf(Buf));
  memset(@Buf[1], $5A, 4);
  memset(@Buf[0], $21, 0);
  Results[9] := $600D0071;
  while true do;
end.
"""
EXPECTED = [16, 0, 0xBF3504F3, 0xBF3504F3, 0, 0x3F000000, 0x3F000000, 0x3F000000, 0xBF000000]


def fill_traces(out, name, target):
    symbols = {parts[2]: int(parts[0], 16)
               for line in (out / (name + '.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    main = symbols['PASCALMAIN']
    routine, = (value for key, value in symbols.items() if key.startswith('MIKROCOMPAT_$$_MIKROMEMSET$'))
    image = (out / (name + '.bin')).read_bytes()
    cpu, _ = adxl.prepare_image(image, target, flash_base=target.flash_base, stop_before=main)
    first = target.ram_base + 0x1000
    events = []
    cpu.hook_add(UC_HOOK_MEM_WRITE, lambda _c, _a, addr, width, value, _u:
                 events.append((addr-first, width, value)), begin=first, end=first+65537)
    counts = [0, 1, 3, 512, 65535]
    for count in counts:
        events.clear()
        cpu.mem_write(first, b'\x11' * (count+2))
        cpu.reg_write(UC_ARM_REG_R0, first+1)
        cpu.reg_write(UC_ARM_REG_R1, 0xA5)
        cpu.reg_write(UC_ARM_REG_R2, count)
        cpu.reg_write(UC_ARM_REG_LR, main|1)
        cpu.emu_start(routine|1, 0, count=1200000)
        assert cpu.reg_read(UC_ARM_REG_PC) == main, (count, hex(cpu.reg_read(UC_ARM_REG_PC)), len(events))
        assert events == [(i+1, 1, 0xA5) for i in range(count)], (count, events[:8], len(events))
        assert bytes(cpu.mem_read(first, count+2)) == b'\x11' + b'\xA5'*count + b'\x11'
    return counts


def main():
    source = write(WORK / 'H7RecordMemory.mpas', PROGRAM)
    unit = write(WORK / 'ProbeQuaternion.mpas', UNIT)
    report = {}
    for part in ('STM32H743VI', 'STM32H723ZG'):
        target = get_target(part)
        report[part] = {}
        for profile in ('debug', 'release'):
            out = WORK / part / profile
            built = apc.build(source, [unit], out, profile, target=part)
            values, _ = observe(out, source.stem, len(EXPECTED), MARKER, target,
                                {'Buf': bytes.fromhex('a55a5a5a5aa5a5')})
            assert values == EXPECTED, (part, profile, values)
            counts = fill_traces(out, source.stem, target)
            report[part][profile] = {
                'recordWords': [hex(value) for value in values],
                'byteWriteCounts': counts, 'binSha256': built['sha256'],
            }
            print(part, profile, len(values), 'constant words and', counts, 'byte writes', flush=True)
    (WORK / 'machine.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
