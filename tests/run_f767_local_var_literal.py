"""Verify local VAR literal wrappers with the full-sized fixed DTCM record."""

import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
import compare_targets as native
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/f767-local-var-literal'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D007C
EXPECTED = [0x2000F000,240,83,84,66,0,90,29,0,77,2]


def fixtures():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    sources = {
        'LocalPacketPort.mpas': '''unit LocalPacketPort;
procedure SendTwice;
function CapturedResult(Index:Word):DWord;
implementation
type TMainBlock=record PayloadBytes:array[0..239] of Byte; end;
var MainBlock:TMainBlock; absolute $2000F000;
    RecordValues:array[0..10] of DWord;
procedure Packet(var Text:string; Payload:^byte; Count:dword);
begin
  RecordValues[0]:=DWord(Payload);
  RecordValues[1]:=Count;
  RecordValues[2]:=Text[0]; RecordValues[3]:=Text[1];
  RecordValues[4]:=Text[2]; RecordValues[5]:=Text[3];
  Text[0]:=#90; RecordValues[6]:=Text[0];
  RecordValues[7]:=Payload^; Inc(Payload);
  RecordValues[8]:=Payload^; Inc(Payload);
  RecordValues[9]:=Payload^;
  Inc(RecordValues[10]);
end;
procedure SendTwice;
begin
  MainBlock.PayloadBytes[0]:=29;
  MainBlock.PayloadBytes[1]:=0;
  MainBlock.PayloadBytes[2]:=77;
  Packet('STB',@MainBlock,SizeOf(MainBlock));
  Packet('STB',@MainBlock,SizeOf(MainBlock));
end;
function CapturedResult(Index:Word):DWord;
begin result:=RecordValues[Index]; end;
end.
''',
        'LocalLiteralProbe.mpas': f'''program LocalLiteralProbe;
uses LocalPacketPort;
var Results:array[0..{len(EXPECTED)}] of DWord;
    K:Word;
begin
  SendTwice;
  for K:=0 to {len(EXPECTED)-1} do Results[K]:=CapturedResult(K);
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
''',
    }
    for name,text in sources.items():
        (inputs/name).write_bytes(text.replace('\n','\r\n').encode('ascii'))
    return inputs/'LocalLiteralProbe.mpas',inputs/'LocalPacketPort.mpas'


def run_native(entry,unit):
    with patch.object(native,'WORK',WORK/'native'):
        compiler = native.prepare_native(TARGET)
        out,built = native.build_native(compiler,TARGET,entry,[unit])
    values = native_values(out,built,TARGET,compiler,entry.stem,len(EXPECTED),MARKER)
    assert values==EXPECTED,values
    return {'values':values,'binSha256':built['sha256']}


def main():
    entry,unit = fixtures()
    tests = {'mPARM':run_native(entry,unit)}
    for profile in ('debug','release'):
        out = WORK/profile
        built = apc.build(entry,[unit],out,profile,target=TARGET.name)
        values,_ = execute_target(out,entry.stem,len(EXPECTED),MARKER,TARGET,inspect_dtcm=True)
        assert values==EXPECTED,(profile,values)
        tests[profile] = {'values':values,'binSha256':built['sha256']}
    report = {'target':TARGET.name,'hardwareTested':False,'profiles':tests}
    (apc.ROOT/'reports/f767-local-var-literal-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
