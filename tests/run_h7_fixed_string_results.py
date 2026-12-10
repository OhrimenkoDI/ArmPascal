"""Execute fixed-string returns and value copies through the ARM backend."""

import json
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.targets import get_target


WORK = apc.ROOT / 'build/fixed-string-results'
NAME = 'FixedStringResultProbe'
OUTPUT = 0x24003000
SOURCE = '''program FixedStringResultProbe;
uses uFixedImport;
type TLocalRow = record
  Marker: Word;
  Text: string[3];
end;
var OutText: string[8];
    LocalRows: array[0..1] of TLocalRow;
    Selection: Byte;
    N: DWord;

function Digits(Value: DWord): string[2];
var A, B: Byte;
begin
  Result:='';
  A := Byte(Value div 10);
  B := Byte(Value mod 10);
  Result := Result + Char(Byte('0') + A);
  Result := Result + Char(Byte('0') + B);
end;

function HexLast(Value: DWord): string[4];
var Digit: Byte;
begin
  Result := 'x';
  Digit := Byte(Value and 15);
  if Digit < 10 then Result := Result + Char(Byte('0') + Digit)
  else Result := Result + Char(Byte('A') + Digit - 10);
end;

begin
  N:=42;
  OutText:=Digits(N);
  System.PByte($24003000)^ := OutText[0];
  System.PByte($24003001)^ := OutText[1];
  System.PByte($24003002)^ := OutText[2];
  OutText:=HexLast(N - 40 + 13);
  System.PByte($24003003)^ := OutText[0];
  System.PByte($24003004)^ := OutText[1];
  System.PByte($24003005)^ := OutText[2];
  OutText:=ImportedDigit(0);
  System.PByte($24003006)^ := OutText[1];
  InitRows;
  Selection:=1;
  LocalRows[Selection].Text:=PublicRows[Selection].Name;
  OutText:='<' + LocalRows[Selection].Text + '>';
  System.PByte($24003007)^ := OutText[0];
  System.PByte($24003008)^ := OutText[1];
  System.PByte($24003009)^ := OutText[2];
  System.PByte($2400300A)^ := OutText[3];
  System.PByte($2400300B)^ := OutText[4];
  Selection:=0;
  OutText:='>' + PublicRows[Selection].Name + '<';
  System.PByte($2400300C)^ := OutText[0];
  System.PByte($2400300D)^ := OutText[1];
  System.PByte($2400300E)^ := OutText[2];
  System.PByte($2400300F)^ := OutText[3];
  System.PByte($24003010)^ := OutText[4];
  System.PByte($24003011)^ := $A7;
  while true do;
end.
'''

IMPORTED = '''unit uFixedImport;
type TPublicRow = record
  Marker: DWord;
  Name: string[3];
end;
var PublicRows: array[0..1] of TPublicRow;
procedure InitRows;
function ImportedDigit(Value: Word): string[3];
implementation
procedure InitRows;
var Row: Byte;
begin
  PublicRows[0].Name := 'aa';
  PublicRows[1].Name := 'bb';
  Row:=1;
  PublicRows[Row].Name := PublicRows[Row].Name + '!';
end;
function ImportedDigit(Value: Word): string[3];
var Digit: Byte;
begin
  Result := 'x';
  Digit := Byte(Value mod 10);
  Result := Result + Char(Byte('0') + Digit);
end;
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
        if (width, value) == (1, 0xA7):
            stopped.append(True)
            machine.emu_stop()

    end = OUTPUT + 17
    cpu.hook_add(UC_HOOK_MEM_WRITE, done, begin=end, end=end)
    cpu.emu_start(reset, 0, count=2_000_000)
    assert stopped == [True]
    result = bytes(cpu.mem_read(OUTPUT, 17))
    assert result == b'42\x00xF\x000<bb!>>aa<\0', (target.name, result)
    return list(result)


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    interface = WORK / 'uFixedImport.mpas'
    interface.write_bytes(IMPORTED.replace('\n', '\r\n').encode('ascii'))
    report = {}
    for name in ('STM32H743VI', 'STM32H723ZG'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            result = apc.build(source, [interface], out, profile, target=name)
            report[name + '/' + profile] = {'observations': observe(out, get_target(name)), 'sha256': result['sha256']}
            print(name, profile, 'fixed string returns and indexed record fields match', flush=True)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
