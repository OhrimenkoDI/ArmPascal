"""Compare bounded single-byte appends with archived ARM fragments from H743."""

import itertools
import json
import struct

from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R4,
    UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_SP, UC_ARM_REG_XPSR,
)

import apc
from compat.targets import get_target
from run_f767_goz_uart import read_symbols
from run_h7_var_string_expressions import FLASH, OLD_RAM, call, listing_code, machine


NAME='StringElementAppendProbe'
WORK=apc.ROOT/'build/h7-string-element-append'
PATTERNS=list(itertools.product((0,1),(0,7,19),(0,1,65,255)))
ROKET='d67465c62a068c523e99286c8f271e8bc7cfd03821703ae7b8695a110982adf4'
RFG='06d5d3337a903b0c766386c20c22446910b9cc67a41baa122748ccb8e70b3779'
SOURCE='''program StringElementAppendProbe;
type TParser = record
  Header: Word;
  Frame: array[0..63] of Byte;
end;
TState = record
  Marker: Word;
  Text: string[20];
end;
var Frames: array[0..1] of TParser;
    Destinations: array[0..1] of TState;
    Dest, Input: string[20];
    LongText: string[500];

procedure AppendBuffer(var Text, Source: string[20]; Position: Byte);
begin
  Text := Text + Source[Position];
end;

procedure AppendFrame(Direction, Position: Byte);
var Octet: Char;
begin
  Octet := Char(Frames[Direction].Frame[3 + Position]);
  Destinations[Direction].Text := Destinations[Direction].Text + Octet;
end;

function HexGlyph(Value: Byte): Char;
begin
  Result := Char(Byte('0') + Value);
end;

function FormatHexByte(Value: Byte): string[2];
var HighGlyph, LowGlyph: Char;
begin
  if Dest[0] <> 'R' then begin
    Result := 'NO';
    Exit;
  end;
  HighGlyph := HexGlyph(Value shr 4);
  LowGlyph := HexGlyph(Value and 15);
  Result := '00';
  Result[0] := HighGlyph;
  Result[1] := LowGlyph;
end;

function Disturb(Value: Byte): string[2];
begin
  Dest := 'mutated';
  Result := 'OK';
end;

procedure AppendLong(var Text: string[500]);
begin
  Text := Text + '.0';
end;

procedure AppendCall;
begin
  Dest := Dest + ':' + Disturb(0) + '?';
end;

begin
  AppendBuffer(Dest, Input, 0);
  AppendFrame(0, 0);
  Dest := 'Ready';
  Dest := 'H=' + FormatHexByte(33) + '!';
  if Dest[4]='!' then AppendCall;
  Dest := Dest + Disturb(0);
  AppendLong(LongText);
  while true do;
end.
'''


def write(cpu, address, value):
    cpu.mem_write(address,struct.pack('<I',value))


def seed(cpu,address,length):
    before=b'Q'*length+b'\0'+b'\xA5'*(21-length)
    cpu.mem_write(address,before)
    return before


def result(before,length,octet,*,archive):
    if octet==0 and not archive:
        return before
    return before[:length]+bytes((octet,0))+before[length+2:]


def archived():
    cpu=machine(0x200000,OLD_RAM,0x80000)
    cases=(('RoketPas',ROKET,0x0802BC4A,0x0802BC68),
           ('RoketPas',ROKET,0x08044250,0x08044264),
           ('RFGrountH743',RFG,0x080019E0,0x08001A28),
           ('RFGrountH743',RFG,0x08000A00,0x08000A16))
    for name,digest,first,stop in cases:
        cpu.mem_write(first,listing_code(name,digest,first,stop))
    cli,parsers,destinations=0x2000081A,0x20001BF8,0x2000066C
    write(cpu,0x0802BF54,cli)
    write(cpu,0x08001AC8,parsers)
    write(cpu,0x08001ACC,destinations)
    stack=OLD_RAM+0x10000
    for direction,position,octet in PATTERNS:
        cpu.reg_write(UC_ARM_REG_SP,stack)
        cpu.reg_write(UC_ARM_REG_R6,position)
        cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
        cpu.mem_write(cli+position,bytes([octet]))
        length=position
        before=seed(cpu,stack+8,length)
        cpu.emu_start(0x0802BC4B,0x0802BC68,count=500)
        assert cpu.reg_read(UC_ARM_REG_PC)==0x0802BC68
        assert bytes(cpu.mem_read(stack+8,22))==result(before,length,octet,archive=True)

        cpu.reg_write(UC_ARM_REG_SP,stack)
        cpu.reg_write(UC_ARM_REG_R4,direction)
        cpu.reg_write(UC_ARM_REG_R5,position)
        cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
        cpu.mem_write(parsers+66*direction+2+3+position,bytes([octet]))
        output=destinations+1276*direction+1192
        before=seed(cpu,output,length)
        cpu.emu_start(0x080019E1,0x08001A28,count=500)
        assert cpu.reg_read(UC_ARM_REG_PC)==0x08001A28
        assert bytes(cpu.mem_read(output,22))==result(before,length,octet,archive=True)


def observe(out,target):
    cpu=machine(target.flash_bytes,target.ram_base,target.ram_bytes)
    image=(out/(NAME+'.bin')).read_bytes()
    cpu.mem_write(FLASH,image)
    stack,reset=struct.unpack_from('<II',image)
    symbols=read_symbols(out/(NAME+'.symbols.txt'))
    buffer,=(address for name,address in symbols.items() if '_$$_APPENDBUFFER$' in name)
    frame,=(address for name,address in symbols.items() if '_$$_APPENDFRAME$' in name)
    parsers,=(address for name,address in symbols.items() if name.endswith('_$$_FRAMES'))
    states,=(address for name,address in symbols.items() if name.endswith('_$$_DESTINATIONS'))
    dest,=(address for name,address in symbols.items() if name.endswith('_$$_DEST'))
    a,b=target.ram_base+0x1000,target.ram_base+0x1100
    for direction,position,octet in PATTERNS:
        length=position
        cpu.mem_write(b+position,bytes([octet]))
        before=seed(cpu,a,length)
        call(cpu,stack,buffer,a,b,position)
        assert bytes(cpu.mem_read(a,22))==result(before,length,octet,archive=False)

        cpu.mem_write(parsers+66*direction+2+3+position,bytes([octet]))
        output=states+24*direction+2
        before=seed(cpu,output,length)
        call(cpu,stack,frame,direction,position)
        assert bytes(cpu.mem_read(output,22))==result(before,length,octet,archive=False)

    cpu.reg_write(UC_ARM_REG_SP,stack)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    cpu.emu_start(reset,0,count=300_000)
    assert bytes(cpu.mem_read(dest,12))==b'H=21!:OK?OK\0'
    long_entry,=(address for name,address in symbols.items() if '_$$_APPENDLONG$' in name)
    long_address=target.ram_base+0x2000
    before=b'Q'*498+b'\0AZ'
    cpu.mem_write(long_address,before+b'Z')
    call(cpu,stack,long_entry,long_address)
    assert bytes(cpu.mem_read(long_address,502))==b'Q'*498+b'.0\0Z'

    too_long=b'Q'*499+b'\0ZZ'
    cpu.mem_write(long_address,too_long)
    cpu.reg_write(UC_ARM_REG_R0,long_address)
    cpu.reg_write(UC_ARM_REG_SP,stack)
    cpu.reg_write(UC_ARM_REG_LR,symbols['_haltproc'] | 1)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    cpu.emu_start(long_entry|1,symbols['_haltproc'],count=30_000)
    assert cpu.reg_read(UC_ARM_REG_PC)==symbols['_haltproc']
    assert bytes(cpu.mem_read(long_address,502))==too_long




def main():
    archived()
    WORK.mkdir(parents=True,exist_ok=True)
    source=WORK/(NAME+'.mpas')
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    report={}
    for name in ('STM32H743VI','STM32H723ZG'):
        for profile in ('debug','release'):
            out=WORK/name/profile
            result=apc.build(source,[],out,profile,target=name)
            observe(out,get_target(name))
            report[name+'/'+profile]={'appendCases':2*len(PATTERNS),'sha256':result['sha256']}
            print(name,profile,'48 appends and concatenation with fixed result pass',flush=True)
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
