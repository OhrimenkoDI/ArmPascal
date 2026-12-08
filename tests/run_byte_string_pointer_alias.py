"""Compare binary byte-pointer forwarding with embedded zero and a Word count."""

import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
import compare_targets as native
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/byte-string-pointer-alias'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D0078
EXPECTED = [5,1,0x91,0,0xA4,0xFF,3]


def fixtures():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    sources = {
        'Sink.mpas': '''unit Sink;
var LastPointer,LastCount:DWord;
    Captured:array[0..4] of Byte;
procedure StorePayload(var A,B:Byte; RemPort,LocPort:Word; Payload:^Byte; Count:Word);
implementation
procedure StorePayload(var A,B:Byte; RemPort,LocPort:Word; Payload:^Byte; Count:Word);
var I:Word;
begin
  LastPointer:=DWord(Payload);
  LastCount:=Count;
  for I:=0 to Count-1 do begin
    Captured[I]:=Payload^;
    Inc(Payload);
  end;
end;
end.
''',
        'Bridge.mpas': '''unit Bridge;
uses Sink;
procedure ForwardPayload(Payload:^Byte; Count:DWord);
implementation
var A,B:Byte;
procedure ForwardPayload(Payload:^Byte; Count:DWord);
var DataAlias:^string[1];
begin
  DataAlias:=Payload;
  StorePayload(A,B,1,2,DataAlias,Count);
end;
end.
''',
        'AliasProbe.mpas': f'''program AliasProbe;
uses Bridge, Sink;
var Results:array[0..{len(EXPECTED)}] of DWord;
    Payload:array[0..4] of Byte;
    I:Word;
    Count:DWord;
begin
  Payload[0]:=$91; Payload[1]:=0; Payload[2]:=$A4; Payload[3]:=$FF; Payload[4]:=3;
  Count:=$10005;
  ForwardPayload(@Payload[0],Count);
  Results[0]:=LastCount;
  if LastPointer=DWord(@Payload[0]) then Results[1]:=1;
  for I:=0 to 4 do Results[2+I]:=Captured[I];
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
''',
    }
    for name,body in sources.items():
        (inputs / name).write_bytes(body.replace('\n','\r\n').encode('ascii'))
    return inputs/'AliasProbe.mpas', [inputs/'Bridge.mpas',inputs/'Sink.mpas']


def main():
    entry,units = fixtures()
    with patch.object(native,'WORK',WORK/'native'):
        compiler = native.prepare_native(TARGET)
        out,built = native.build_native(compiler,TARGET,entry,units)
    values = native_values(out,built,TARGET,compiler,entry.stem,len(EXPECTED),MARKER)
    assert values==EXPECTED,values
    tests = {'mPARM':{'values':values,'binSha256':built['sha256']}}
    for profile in ('debug','release'):
        out = WORK/profile
        built = apc.build(entry,units,out,profile,target=TARGET.name)
        values,_ = execute_target(out,entry.stem,len(EXPECTED),MARKER,TARGET)
        assert values==EXPECTED,(profile,values)
        tests[profile] = {'values':values,'binSha256':built['sha256']}
    report = {'target':TARGET.name,'hardwareTested':False,'profiles':tests}
    (apc.ROOT/'reports/byte-string-pointer-alias-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
