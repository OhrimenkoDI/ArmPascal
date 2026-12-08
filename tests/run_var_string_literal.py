"""Probe addressable stack copies of literals passed to legacy VAR strings."""

import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
import compare_targets as native
from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject
from compat.targets import get_target
from run_record_strings import native_values


WORK = native.ROOT / 'build/var-string-literal'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D0076
EXPECTED = [1,1,90,33,69,5,4,42,90,2,298]


def fixtures():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    sources = {
        'LiteralOps.mpas': '''unit LiteralOps;
var MutatedFirst, MutatedLast, InitialFirst, ComparedLength, PacketLength, PacketValue, PacketFirst, Visits, PacketScanSum:dword;
    Saved:^byte;
function Match(Count:byte; var FirstText,SecondText:string):boolean;
procedure Packet(var Header:string; Payload:^byte; Count:dword);
procedure ScanPacket(var Header:string; Payload:^byte; Count:dword);
procedure CaptureLiteral(var Header:string; Payload:^byte; Count:dword);
implementation
function Match(Count:byte; var FirstText,SecondText:string):boolean;
var I:byte;
begin
  Inc(Visits);
  InitialFirst:=FirstText[0];
  ComparedLength:=Length(FirstText);
  result:=(FirstText[0]=SecondText[0]) and (FirstText[Count]=#0);
  for I:=0 to Count-1 do
    result:=result and (FirstText[I]=SecondText[I]);
  FirstText[0]:=#90;
  FirstText[Count]:=#33;
  MutatedFirst:=FirstText[0]; MutatedLast:=FirstText[Count];
  FirstText[Count]:=#0;
end;
procedure Packet(var Header:string; Payload:^byte; Count:dword);
begin
  PacketLength:=Length(Header);
  PacketValue:=Payload^;
  Header[0]:=#90;
  PacketFirst:=Header[0];
end;
procedure ScanPacket(var Header:string; Payload:^byte; Count:dword);
var I:word;
begin
  PacketScanSum:=0;
  I:=0;
  while Header[I]<>0 do begin
    PacketScanSum:=PacketScanSum+Header[I];
    Inc(I);
  end;
end;
procedure CaptureLiteral(var Header:string; Payload:^byte; Count:dword);
begin
  Saved:=@Header[0];
  Header[0]:=#90;
end;
end.
''',
        'LiteralProbe.mpas': f'''program LiteralProbe;
uses LiteralOps;
var Results:array[0..{len(EXPECTED)}] of DWord;
    InputText:string[8]; Value:byte;
begin
  InputText:='EHLO!';
  if Match(5,'EHLO!',InputText) then Results[0]:=1;
  if Match(5,'EHLO!',InputText) then Results[1]:=1;
  Results[2]:=MutatedFirst; Results[3]:=MutatedLast;
  Results[4]:=InitialFirst; Results[5]:=ComparedLength;
  Value:=42; Packet('VER=',@Value,1);
  Results[6]:=PacketLength; Results[7]:=PacketValue;
  Results[8]:=PacketFirst; Results[9]:=Visits;
  ScanPacket('VER=',@Value,1); Results[10]:=PacketScanSum;
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
''',
        'LiteralEscape.mpas': f'''program LiteralEscape;
uses LiteralOps;
var Results:array[0..4] of DWord;
    Value:byte; FirstPointer:^byte;
begin
  CaptureLiteral('ABC',@Value,1);
  Results[0]:=Saved^; FirstPointer:=Saved;
  CaptureLiteral('DEF',@Value,1);
  Results[1]:=Saved^;
  Results[2]:=DWord(FirstPointer); Results[3]:=DWord(Saved);
  Results[4]:=${MARKER:08X};
  while true do;
end.
''',
    }
    for name, body in sources.items():
        (inputs / name).write_bytes(body.replace('\n','\r\n').encode('ascii'))
    return inputs / 'LiteralProbe.mpas', inputs / 'LiteralEscape.mpas', inputs / 'LiteralOps.mpas'


def run_native(entry, escape, unit):
    with patch.object(native,'WORK',WORK/'native'):
        compiler = native.prepare_native(TARGET)
        out, built = native.build_native(compiler,TARGET,entry,[unit],libraries=['__Lib_String.emcl'])
        values = native_values(out,built,TARGET,compiler,entry.stem,len(EXPECTED),MARKER)
        assert values == EXPECTED, values
        escaped_out, escaped = native.build_native(compiler,TARGET,escape,[unit],libraries=['__Lib_String.emcl'])
        escaped_values = native_values(escaped_out,escaped,TARGET,compiler,escape.stem,4,MARKER)
        assert escaped_values[:2] == [90,90], escaped_values
    return {'direct': {'values': values,'binSha256': built['sha256']},
            'afterCall': {'values': escaped_values,'binSha256': escaped['sha256']}}


def main():
    entry, escape, unit = fixtures()
    report = {'target': TARGET.name, 'hardwareTested': False,'mPARM': run_native(entry,escape,unit),'profiles': {}}
    for profile in ('debug','release'):
        out = WORK / profile
        built = apc.build(entry,[unit],out,profile,target=TARGET.name)
        values, _ = execute_target(out,entry.stem,len(EXPECTED),MARKER,TARGET)
        assert values == EXPECTED,(profile,values)
        report['profiles'][profile] = {'values': values,'binSha256': built['sha256']}
    paths = [escape,unit]
    sources = [path.read_text(encoding='ascii') for path in paths]
    project = StringProject(sources,paths)
    try:
        translate(sources[0],str(escape),target=TARGET.name,project_string_storage=project)
    except CompatibilityError as error:
        assert error.code=='MP016' and 'address escape' in str(error),error
        report['addressEscapeRejected'] = True
    else:
        raise AssertionError('The adapter accepted a procedure that saves the temporary address')
    (apc.ROOT/'reports/var-string-literal-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
