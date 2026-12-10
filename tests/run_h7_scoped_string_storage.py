"""Check storage widths and contents for equal local names in disjoint scopes."""

import json
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.targets import get_target


WORK = apc.ROOT / 'build/scoped-string-storage'
NAME = 'ScopedStringStorageProbe'
OUTPUT, MARKER = 0x24003000, 0xCD
SOURCE = '''program ScopedStringStorageProbe;
var Buffer: Byte;

procedure Small;
var Buffer: array[3] of Char;
begin
  Buffer[0]:=128;
  System.PByte($24003000)^ := Byte(Buffer[0]);
  System.PByte($24003001)^ := SizeOf(Buffer);
end;

procedure Large;
var Buffer: array[7] of Char;
begin
  Buffer[6]:=254;
  System.PByte($24003002)^ := Byte(Buffer[6]);
  System.PByte($24003003)^ := SizeOf(Buffer);
end;

procedure ReadText(var Buffer: string[6]);
begin
  System.PByte($24003004)^ := Buffer[1];
  System.PByte($24003005)^ := Length(Buffer);
  System.PByte($24003006)^ := SizeOf(Buffer);
end;

procedure Text;
var Buffer: string[6];
begin
  Buffer := 'aB09';
  ReadText(Buffer);
end;

begin
  Buffer:=123;
  Small;
  Large;
  Text;
  System.PByte($24003007)^ := Buffer;
  System.PByte($24003008)^ := $CD;
  while true do;
end.
'''


def observe(out, target):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address, size in ((target.flash_base, target.flash_bytes), (target.ram_base, target.ram_bytes),
                          (0xE000E000, 0x2000)):
        cpu.mem_map(address, size)
    image = (out / (NAME + '.bin')).read_bytes()
    cpu.mem_write(target.flash_base, image)
    stack, reset = struct.unpack_from('<II', image)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    stopped = []

    def done(machine, _access, _address, width, value, _context):
        if (width, value) == (1, MARKER):
            stopped.append(True)
            machine.emu_stop()

    end = OUTPUT + 8
    cpu.hook_add(UC_HOOK_MEM_WRITE, done, begin=end, end=end)
    cpu.emu_start(reset, 0, count=2_000_000)
    assert stopped == [True]
    result = list(cpu.mem_read(OUTPUT, 8))
    assert result == [128, 4, 254, 8, 66, 4, 7, 123], (target.name, result)
    return result


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    report = {}
    for name in ('STM32H743VI', 'STM32H723ZG'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            result = apc.build(source, [], out, profile, target=name)
            report[name + '/' + profile] = {'observations': observe(out, get_target(name)), 'sha256': result['sha256']}
            print(name, profile, 'independent Char array widths and string values match', flush=True)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
