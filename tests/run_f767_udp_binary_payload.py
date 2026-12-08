"""Compare a bounded GOZ-style binary UDP formatter with the native result."""

import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
from audit_goz_f767_udp_binary_payload import PAYLOAD, expected_frame
import compare_targets as native
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/f767-udp-binary-payload'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D007B
EXPECTED = [*expected_frame(PAYLOAD),*expected_frame(b''),1]


def crc_table():
    entries = []
    for seed in range(256):
        word = seed
        for _ in range(8):
            word = (word >> 1) ^ (0xEDB88320 if word & 1 else 0)
        entries.append(f'${word:08X}')
    return ',\n  '.join(','.join(entries[i:i+8]) for i in range(0,len(entries),8))


def fixture():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    entry = inputs/'UdpBinaryProbe.mpas'
    suffix = '\n'.join(f'  Buffer[Offset+{i}]:=ChecksumText[{i}];' for i in range(8))
    source = f'''program UdpBinaryProbe;
const Table:array[0..255] of DWord=(
  {crc_table()});
var Results:array[0..{len(EXPECTED)}] of DWord;
    Payload:array[0..4] of Byte;
    InputPointer:^Byte;
    HeaderText:string[4];
    Buffer:array[64] of Char;
    J,Position,FrameLength:Word;

procedure BuildFrame(var Header:string; P1:^Byte; N:DWord);
var I,Offset:Word;
    Crc:DWord;
    ChecksumText:string[8];
begin
  Offset:=1;
  Crc:=$FFFFFFFF;
  Buffer[0]:='@';
  I:=0;
  while Header[I]<>0 do begin
    Buffer[Offset]:=Header[I];
    Crc:=(Crc shr 8) xor Table[Byte(Buffer[Offset]) xor Lo(Crc)];
    Inc(Offset);
    Inc(I);
  end;
  I:=0;
  while I<N do begin
    Buffer[Offset]:=P1^;
    Crc:=(Crc shr 8) xor Table[P1^ xor Lo(Crc)];
    Inc(Offset);
    Inc(I);
    Inc(P1);
  end;
  Buffer[Offset]:=Byte('*');
  Crc:=(Crc shr 8) xor Table[Byte('*') xor Lo(Crc)];
  Inc(Offset);
  LongWordToHex(not Crc,ChecksumText);
{suffix}
  Buffer[Offset+8]:=#13;
  FrameLength:=Offset+9;
end;

begin
  Payload[0]:=$91; Payload[1]:=$00; Payload[2]:=$A4; Payload[3]:=$FF; Payload[4]:=$03;
  InputPointer:=@Payload[0];
  HeaderText:='STB';
  Position:=0;
  BuildFrame(HeaderText,InputPointer,5);
  for J:=0 to FrameLength-1 do begin Results[Position]:=Byte(Buffer[J]); Inc(Position); end;
  BuildFrame(HeaderText,InputPointer,0);
  for J:=0 to FrameLength-1 do begin Results[Position]:=Byte(Buffer[J]); Inc(Position); end;
  if DWord(InputPointer)=DWord(@Payload[0]) then Results[Position]:=1;
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
'''
    entry.write_bytes(source.replace('\n','\r\n').encode('ascii'))
    return entry


def run_native(entry):
    with patch.object(native,'WORK',WORK/'native'):
        compiler = native.prepare_native(TARGET)
        out,built = native.build_native(compiler,TARGET,entry,[])
    values = native_values(out,built,TARGET,compiler,entry.stem,len(EXPECTED),MARKER)
    assert values==EXPECTED,values
    return {'values':values,'binSha256':built['sha256']}


def main():
    entry = fixture()
    tests = {'mPARM':run_native(entry)}
    for profile in ('debug','release'):
        out = WORK/profile
        built = apc.build(entry,[],out,profile,target=TARGET.name)
        values,_ = execute_target(out,entry.stem,len(EXPECTED),MARKER,TARGET)
        assert values==EXPECTED,(profile,values)
        tests[profile] = {'values':values,'binSha256':built['sha256']}
    report = {'target':TARGET.name,'hardwareTested':False,'profiles':tests}
    (apc.ROOT/'reports/f767-udp-binary-payload-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
