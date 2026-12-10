"""Check byte reads, writes and pointer increments through a legacy caret cast."""

import json
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

import apc
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_goz_f401_full import adxl


NAME = 'BytePointerProbe'
WORK = apc.ROOT / 'build/byte-pointer-assignments'
SOURCE = '''program BytePointerProbe;
type TPacket = record
  Lead, Payload, Tail: DWord;
end;
var Packet: TPacket;
    Results: array[0..2] of DWord;
procedure RunProbe;
var Cursor: ^Byte;
begin
  Cursor:=^Byte(@Packet.Payload);
  Results[0]:=Cursor^;
  Inc(Cursor);
  Results[1]:=Cursor^;
  Inc(Cursor);
  Cursor^:=$9A;
  Inc(Cursor);
  Results[2]:=Cursor^;
end;
begin
  RunProbe;
  while true do;
end.
'''


def verify(output, target):
    image = (output / (NAME + '.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0], 16)
               for line in (output / (NAME + '.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    main = symbols['PASCALMAIN']
    run, = (value for name, value in symbols.items() if name.endswith('_$$_RUNPROBE'))
    packet, = (value for name, value in symbols.items() if name.endswith('_$$_PACKET'))
    results, = (value for name, value in symbols.items() if name.endswith('_$$_RESULTS'))
    cpu, _ = adxl.prepare_image(image, target, flash_base=target.flash_base, stop_before=main)
    cpu.mem_write(packet, struct.pack('<III', 0x11223344, 0x88776655, 0x99AABBCC))
    events = []

    def data(uc, access, address, width, value, _user):
        assert width == 1
        read = access == UC_MEM_READ
        if read:
            value = uc.mem_read(address, width)[0]
        events.append(('read' if read else 'write', address - packet, value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, data, begin=packet, end=packet+11)
    cpu.reg_write(UC_ARM_REG_LR, main | 1)
    cpu.emu_start(run | 1, 0, count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == main
    assert events == [('read', 4, 0x55), ('read', 5, 0x66), ('write', 6, 0x9A), ('read', 7, 0x88)], events
    assert struct.unpack('<III', cpu.mem_read(packet, 12)) == (0x11223344, 0x889A6655, 0x99AABBCC)
    assert struct.unpack('<III', cpu.mem_read(results, 12)) == (0x55, 0x66, 0x88)
    return events


def main():
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    report = {}
    for part in ('STM32H743VI', 'STM32H723ZG', 'STM32F767ZI', 'STM32F401RC'):
        target = get_target(part)
        for profile in ('debug', 'release'):
            out = WORK / part / profile
            result = apc.build(source, [], out, profile, target=part)
            events = verify(out, target)
            report[part + '/' + profile] = {'sha256': result['sha256'], 'events': events}
            print(part, profile, len(events), 'verified byte accesses', flush=True)
    (WORK / 'machine.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
