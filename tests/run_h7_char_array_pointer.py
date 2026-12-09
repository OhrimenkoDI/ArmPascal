"""Run typed Char array pointers and imported Char arguments in neutral H7 images."""

import json
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.frontend import CompatibilityError
from compat.targets import get_target


WORK = apc.ROOT / 'build/h7-char-array-pointer'
NAME = 'CharArrayPointerProbe'
TARGETS = ('STM32H743VI', 'STM32H723ZG')
OUTPUT = 0x24003000
SOURCE = '''program CharArrayPointerProbe;
uses uCharPointers, uCharReceiver;
var C, D: Char;
    I: Word;
begin
  Ranged:=Pointer($24001000);
  Counted:=Pointer($24002000);
  System.PByte($24001000)^:=$80;
  System.PByte($24001004)^:=$FE;
  C:=Ranged^[-2];
  D:=Ranged^[2];
  System.PByte($24003000)^ := ReadOrdinal(C);
  System.PByte($24003001)^ := Byte(D);
  System.PByte($24003002)^ := SizeOf(Ranged^);
  System.PByte($24003003)^ := SizeOf(Counted^);
  I:=0;
  while I<256 do begin
    System.PByte($24002004)^:=Byte(I);
    C:=Counted^[4];
    System.PByte($24003004+I)^ := ReadOrdinal(C);
    Inc(I);
  end;
  System.PByte($24003104)^:=$CD;
  while true do;
end.
'''
ARRAYS = '''unit uCharPointers;
var Ranged: ^array[-2..2] of Char;
var Counted: ^array[0x4] of Char;
implementation
end.
'''
RECEIVER = '''unit uCharReceiver;
function ReadOrdinal(Arg: Char): Byte;
implementation
function ReadOrdinal(Arg: Char): Byte;
begin Result:=Byte(Arg); Arg:=#0; end;
end.
'''


def write(name, source):
    path = WORK / name
    path.write_bytes(source.replace('\n', '\r\n').encode('ascii'))
    return path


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
        if (width, value) == (1, 0xCD):
            stopped.append(True)
            machine.emu_stop()

    end = OUTPUT + 260
    cpu.hook_add(UC_HOOK_MEM_WRITE, done, begin=end, end=end)
    cpu.emu_start(reset, 0, count=2_000_000)
    assert stopped == [True]
    assert cpu.mem_read(OUTPUT, 260) == bytes((0x80, 0xFE, 5, 5)) + bytes(range(256))


def reject_ambiguous(storage, receiver):
    duplicate = write('uDuplicate.mpas', RECEIVER.replace('uCharReceiver', 'uDuplicate'))
    bad_main = write('BadCharCall.mpas', SOURCE.replace(NAME, 'BadCharCall')
                     .replace('uCharPointers, uCharReceiver;', 'uCharPointers, uCharReceiver, uDuplicate;'))
    try:
        apc.build(bad_main, [storage, receiver, duplicate], WORK / 'rejected', 'release', target=TARGETS[0])
    except CompatibilityError as error:
        assert (error.code, error.line) == ('MP017', 12), str(error)
    else:
        raise AssertionError('Ambiguous imported Char function was accepted')


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = write(NAME + '.mpas', SOURCE)
    storage = write('uCharPointers.mpas', ARRAYS)
    receiver = write('uCharReceiver.mpas', RECEIVER)
    reject_ambiguous(storage, receiver)
    report = {}
    for target in map(get_target, TARGETS):
        for profile in ('debug', 'release'):
            out = WORK / target.name / profile
            result = apc.build(source, [storage, receiver], out, profile, target=target.name)
            observe(out, target)
            report[target.name + '/' + profile] = {'observations': 260, 'sha256': result['sha256']}
            print(target.name, profile, '260 Char storage and parameter values match', flush=True)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
