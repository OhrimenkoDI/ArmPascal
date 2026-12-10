"""Compare ByteToStr and the VAR prefix argument against archived ARM code."""

import json
import re
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7,
)

import apc
from compat.corpus import sha
from compat.targets import get_target
from run_f767_goz_uart import read_symbols
from run_goz_shuttle_timer_predicates import machine_bytes


WORK = apc.ROOT / 'build/h7-var-string-expressions'
NAME = 'VarStringExprProbe'
FLASH, OLD_RAM, NEW_RAM = 0x08000000, 0x20000000, 0x24000000
STOP = FLASH + 0xFFFF0
LEFT_OFFSET, RIGHT_OFFSET = 0x1000, 0x1100
PREFIX = b'capture'
SENTINEL = b'\xA5'

PROGRAM = '''program VarStringExprProbe;
uses uPrefixCompare;
const Width = 8;
var Formatted: string[5];
    FormattedInteger: string[7];
    First, Second: string[80];
    Value: Byte;

procedure FormatOctet(Octet: Byte; var Buffer: string[5]);
begin
  ByteToStr(Octet, Buffer);
end;

procedure FormatInteger(Number: Integer; var Buffer: string[7]);
begin
  IntToStr(Number, Buffer);
end;

function Matches(var Input, Reference: string[80]): Boolean;
begin
  Result := True and TestFirstStr(Width, Input + ' ', Reference);
end;

function EqualsLiteral(var Text: string[80]): Boolean;
begin
  Result := TestAllStr('capture ', Text);
end;

function ReadDigit(var Text: string[80]; Offset: Byte; var Digit: Byte): Boolean;
begin
  Result := False;
  if not ReadNibble(Text[Offset+1], Digit) then Exit;
  Result := True;
end;

begin
  FormatOctet(Value, Formatted);
  FormatInteger(-32768, FormattedInteger);
  ReadDigit(First, 0, Value);
  if EqualsLiteral(Second) or Matches(First, Second) then
    System.PByte($24001200)^ := 1;
  while true do;
end.
'''

HELPER = '''unit uPrefixCompare;
function TestFirstStr(Count: Byte; var Input, Reference: string): Boolean;
function ReadNibble(Value: Char; var Digit: Byte): Boolean;
function TestAllStr(var Left, Right: string): Boolean;
implementation
function TestAllStr(var Left, Right: string): Boolean;
begin
  Result := (StrCmp(Left, Right) = 0);
end;
function ReadNibble(Value: Char; var Digit: Byte): Boolean;
begin
  Result := True;
  if (Value >= '0') and (Value <= '9') then Digit := Byte(Value) - Byte('0')
  else if (Value >= 'A') and (Value <= 'F') then Digit := Byte(Value) - Byte('A') + 10
  else if (Value >= 'a') and (Value <= 'f') then Digit := Byte(Value) - Byte('a') + 10
  else begin
    Digit := 0;
    Result := False;
  end;
end;
function TestFirstStr(Count: Byte; var Input, Reference: string): Boolean;
var Position: Byte;
begin
  Result := True;
  for Position := 0 to Count-1 do
    Result := Result and (Input[Position] = Reference[Position]);
end;
end.
'''


def listing_code(name, digest, first, end):
    path = apc.ROOT / 'legacy-snapshots/listings-20261207' / name / (name + '.lst')
    assert sha(path) == digest
    lines = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)',
                       path.read_text(encoding='cp1251'), re.M)
    return machine_bytes({int(address, 16): (opcode, op) for address, opcode, op in lines}, first, end)


def machine(flash_size, ram, ram_size):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address, size in ((FLASH, flash_size), (ram, ram_size), (0xE000E000, 0x2000)):
        cpu.mem_map(address, size)
    return cpu


def call(cpu, stack, entry, *args, limit=100_000):
    for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), args):
        cpu.reg_write(reg, value)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    cpu.emu_start(entry | 1, STOP, count=limit)
    assert cpu.reg_read(UC_ARM_REG_PC) == STOP
    return bool(cpu.reg_read(UC_ARM_REG_R0))


def format_bytes(cpu, stack, fmt, output):
    result = []
    for value in range(256):
        cpu.mem_write(output-1, SENTINEL*7)
        call(cpu, stack, fmt, value, output)
        actual = bytes(cpu.mem_read(output-1, 7))
        expected = SENTINEL + f'{value:3d}'.encode('ascii') + b'\0' + SENTINEL*2
        assert actual == expected, (value, actual, expected)
        result.append(actual[1:5])
    return result


def signed_formats(cpu, stack, fmt, output):
    for value in range(-32768,32768):
        cpu.mem_write(output-1,SENTINEL*10)
        call(cpu,stack,fmt,value&0xffffffff,output)
        actual=bytes(cpu.mem_read(output-1,10))
        expected=SENTINEL+f'{value:6d}'.encode('ascii')+b'\0'+SENTINEL*2
        assert actual==expected,(value,actual,expected)


def examples():
    good = PREFIX + b' '
    return [good, *(good[:i]+b'Q'+good[i+1:] for i in range(len(good))), good+b'extra']


def archived():
    fmt, compare = 0x0804FA44, 0x080033DC
    cpu = machine(0x200000, OLD_RAM, 0x80000)
    cpu.mem_write(fmt, listing_code('RoketPas',
        'd67465c62a068c523e99286c8f271e8bc7cfd03821703ae7b8695a110982adf4', fmt, 0x0804FA7C))
    cpu.mem_write(compare, listing_code('RFGrountH743',
        '06d5d3337a903b0c766386c20c22446910b9cc67a41baa122748ccb8e70b3779', compare, 0x08003422))
    stack, left, right = OLD_RAM+0x70000, OLD_RAM+LEFT_OFFSET, OLD_RAM+RIGHT_OFFSET
    rows = format_bytes(cpu, stack, fmt, left)
    integer_entry=0x080092EC
    cpu.mem_write(integer_entry,listing_code('RoketPas',
        'd67465c62a068c523e99286c8f271e8bc7cfd03821703ae7b8695a110982adf4',
        integer_entry,0x08009378))
    cpu.mem_write(0x08009378,struct.pack('<i',-32768))
    signed_formats(cpu,stack,integer_entry,left)
    cpu.mem_write(left, PREFIX+b' \0')
    prefix_values = []
    for text in examples():
        cpu.mem_write(right, text+b'\0')
        actual = call(cpu, stack, compare, 8, left, right)
        assert actual == text.startswith(PREFIX+b' '), text
        prefix_values.append(actual)
    nibble=0x08003DE8
    cpu.mem_write(nibble,listing_code('RFGrountH743',
        '06d5d3337a903b0c766386c20c22446910b9cc67a41baa122748ccb8e70b3779',nibble,0x08003E76))
    hex_values=[]
    for value in range(256):
        cpu.mem_write(right,SENTINEL)
        parsed=call(cpu,stack,nibble,value,right)
        digit=cpu.mem_read(right,1)[0]
        glyph=chr(value)
        valid=glyph in '0123456789ABCDEFabcdef'
        assert (parsed,digit)==(valid,int(glyph,16) if valid else 0)
        hex_values.append((parsed,digit))
    equal,strcmp=0x08003558,0x08001BB4
    digest='06d5d3337a903b0c766386c20c22446910b9cc67a41baa122748ccb8e70b3779'
    cpu.mem_write(equal,listing_code('RFGrountH743',digest,equal,0x08003578))
    cpu.mem_write(strcmp,listing_code('RFGrountH743',digest,strcmp,0x08001BF8))
    cpu.mem_write(left,PREFIX+b' \0')
    equal_values=[]
    for text in [b'',PREFIX,*examples()]:
        cpu.mem_write(right,text+b'\0')
        actual=call(cpu,stack,equal,left,right)
        assert actual==(text==PREFIX+b' ')
        equal_values.append(actual)
    return rows, prefix_values, hex_values, equal_values


def observe(out, target, legacy):
    cpu = machine(target.flash_bytes, target.ram_base, target.ram_bytes)
    image = (out / (NAME + '.bin')).read_bytes()
    cpu.mem_write(FLASH, image)
    stack, = struct.unpack_from('<I', image)
    symbols = read_symbols(out / (NAME + '.symbols.txt'))
    fmt, = (value for name, value in symbols.items() if '_$$_FORMATOCTET$' in name)
    compare, = (value for name, value in symbols.items() if '_$$_MATCHES$' in name)
    left,right=NEW_RAM+LEFT_OFFSET,NEW_RAM+RIGHT_OFFSET
    assert format_bytes(cpu, stack, fmt, left) == legacy[0]
    integer_entry,=(value for name,value in symbols.items() if '_$$_FORMATINTEGER$' in name)
    signed_formats(cpu,stack,integer_entry,left)
    for reference, expected in zip(examples(), legacy[1], strict=True):
        source=PREFIX+b'\0'+SENTINEL*73
        saved=reference+b'\0'+SENTINEL*(80-len(reference))
        cpu.mem_write(left,source)
        cpu.mem_write(right,saved)
        assert call(cpu,stack,compare,left,right)==expected
        assert bytes(cpu.mem_read(left,81))==source
        assert bytes(cpu.mem_read(right,81))==saved
    cpu.mem_write(left,b'cr\0'+SENTINEL*78)
    cpu.mem_write(right,b'cr \0\0\0\0\0'+SENTINEL*73)
    assert call(cpu,stack,compare,left,right)
    cpu.mem_write(right+6,b'Q')
    assert not call(cpu,stack,compare,left,right)
    equal_entry, = (value for name,value in symbols.items() if '_$$_EQUALSLITERAL$' in name)
    for reference,expected in zip([b'',PREFIX,*examples()],legacy[3],strict=True):
        saved=reference+b'\0'+SENTINEL*(80-len(reference))
        cpu.mem_write(right,saved)
        assert call(cpu,stack,equal_entry,right)==expected
        assert bytes(cpu.mem_read(right,81))==saved
    digit_entry, = (value for name,value in symbols.items() if '_$$_READDIGIT$' in name)
    for value,(parsed,digit) in enumerate(legacy[2]):
        cpu.mem_write(left,b'x'+bytes([value])+b'\0')
        cpu.mem_write(right-1,SENTINEL*3)
        assert call(cpu,stack,digit_entry,left,0,right)==parsed
        assert bytes(cpu.mem_read(right-1,3))==SENTINEL+bytes([digit])+SENTINEL


def main():
    legacy=archived()
    WORK.mkdir(parents=True,exist_ok=True)
    source, unit=WORK/(NAME+'.mpas'),WORK/'uPrefixCompare.mpas'
    for path,text in ((source,PROGRAM),(unit,HELPER)):
        path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    report={}
    for name in ('STM32H743VI','STM32H723ZG'):
        for profile in ('debug','release'):
            out=WORK/name/profile
            result=apc.build(source,[unit],out,profile,target=name)
            observe(out,get_target(name),legacy)
            report[name+'/'+profile]={'byteCases':256,'integerCases':65536,'archivedPrefixCases':len(examples()),
                                       'shortPrefixCases':2,'nibbleCases':256,'equalityCases':len(legacy[3]),'sha256':result['sha256']}
            print(name,profile,'256 Byte and 65536 Integer formats, 256 Char values, 12 prefixes and 12 equalities pass',flush=True)
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
