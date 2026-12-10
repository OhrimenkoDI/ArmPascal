"""Exercise unsigned CVR XOR and ordinal Char-buffer operations on H7."""

import json
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

import apc
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_goz_f401_full import adxl


WORK = apc.ROOT / 'build/h7-systick-xor-char-bytes'
NAME = 'CoreByteProbe'
CVR = 0xE000E018
SCALE = 0x9E3779B9
WORDS = [0, 1, 2, 0x12345678, 0x80000000, 0xFFFFFFFF]
CURRENTS = [0, 1, 0x12ABC, 0xFFFFFF]
INPUT = """unit CoreProbeInput;
var InputValue, Sampled: DWord;
function Sample: DWord;
implementation
function Sample: DWord;
begin
  Sampled := InputValue;
  Result := InputValue;
end;
end.
"""
PROGRAM = """program CoreByteProbe;
uses CoreProbeInput;
var SourceBuf, TargetBuf: array[1..5] of Char;
    Index: Byte;
    WordValue, Matched: DWord;
procedure RunProbe;
begin
  WordValue := STK_CVR xor (Sample() * $9E3779B9);
  SourceBuf[1] := #255;
  SourceBuf[2] := 'B';
  SourceBuf[3] := #0;
  TargetBuf[3] := #128;
  TargetBuf[4] := 'Z';
  Index := 1;
  while (SourceBuf[Index] <> #0) and (Index < 5) do begin
    TargetBuf[Index] := SourceBuf[Index];
    Inc(Index);
  end;
  TargetBuf[5] := TargetBuf[4];
  if (#255 = TargetBuf[1]) and (TargetBuf[2] > 'A') then Matched := 1;
end;
begin
  RunProbe;
  while true do;
end.
"""


def verify(out, target):
    image = (out/(NAME+'.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0], 16)
               for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    main = symbols['PASCALMAIN']
    run, = (value for key,value in symbols.items() if key.endswith('_$$_RUNPROBE'))

    def address(name):
        result, = (value for key,value in symbols.items() if key.endswith('_$$_'+name.upper()))
        return result

    cpu, _ = adxl.prepare_image(image, target, flash_base=target.flash_base, stop_before=main)
    sampled = address('Sampled')
    source, dest = address('SourceBuf'), address('TargetBuf')
    result, matched = address('WordValue'), address('Matched')
    events = []
    watched = {CVR, sampled, source, source+1, source+2, dest, dest+1, dest+2, dest+3, dest+4}

    def memory(_uc, access, addr, width, value, _user):
        if addr in watched:
            direction = 'read' if access == UC_MEM_READ else 'write'
            events.append((direction, addr, width, value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory)
    for word in WORDS:
        for tick in CURRENTS:
            cpu.mem_write(address('InputValue'), struct.pack('<I', word))
            cpu.mem_write(CVR, struct.pack('<I', tick))
            cpu.mem_write(dest, b'\x11'*6)
            cpu.mem_write(matched, b'\0'*4)
            events.clear()
            cpu.reg_write(UC_ARM_REG_LR, main|1)
            cpu.emu_start(run|1, 0, count=2000)
            assert cpu.reg_read(UC_ARM_REG_PC) == main
            actual, = struct.unpack('<I',cpu.mem_read(result,4))
            assert actual == (((word*SCALE)&0xFFFFFFFF) ^ tick), (word,tick,actual)
            assert [event for event in events if event[1] in (sampled,CVR)] == [
                ('write',sampled,4,word), ('read',CVR,4,0),
            ], events
            assert bytes(cpu.mem_read(dest,6)) == bytes.fromhex('ff42805a5a11')
            assert bytes(cpu.mem_read(matched,4)) == b'\x01\x00\x00\x00'
            assert [event for event in events if event[1] in (dest,dest+1,dest+4) and event[0]=='write'] == [
                ('write',dest,1,255), ('write',dest+1,1,66), ('write',dest+4,1,90),
            ], events
            assert all(event[2]==1 for event in events if event[1] not in (sampled,CVR)), events
    return len(WORDS)*len(CURRENTS)


def main():
    source = write(WORK / (NAME+'.mpas'), PROGRAM)
    unit = write(WORK / 'CoreProbeInput.mpas', INPUT)
    report = {}
    for part in ('STM32H743VI','STM32H723ZG'):
        report[part] = {}
        for profile in ('debug','release'):
            out = WORK / part / profile
            built = apc.build(source, [unit], out, profile, target=part, libraries=['systick-h7'])
            cases = verify(out, get_target(part))
            report[part][profile] = {'cases':cases,'binSha256':built['sha256']}
            print(part, profile, cases, 'CVR/Char cases', flush=True)
    (WORK/'machine.json').write_text(json.dumps(report,indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
