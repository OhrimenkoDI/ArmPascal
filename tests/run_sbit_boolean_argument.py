"""Compare a typed Boolean sbit argument passed to a legacy string procedure."""

import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
import compare_targets as native
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/sbit-boolean-argument'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D0074
EXPECTED = [7,0,66,0xffffffff,66,0xffffffff]


def fixtures():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    sources = {
        'StatusPort.mpas': '''unit StatusPort;
var MainStatus:DWord; absolute $2000F000;
    NeedTestCRC32:sbit at MainStatus.7;
implementation
end.
''',
        'CRCProbe.mpas': '''unit CRCProbe;
var ReceivedFlag:DWord;
procedure CalcCRC32st(var SourceText,ReceiverText:string; Count:byte; NeedTestCRC32:boolean);
implementation
procedure CalcCRC32st(var SourceText,ReceiverText:string; Count:byte; NeedTestCRC32:boolean);
begin
  ReceivedFlag:=DWord(NeedTestCRC32);
  if NeedTestCRC32 then ReceiverText[0]:=SourceText[1] else ReceiverText[0]:=Count;
end;
end.
''',
        'CallProbe.mpas': f'''program CallProbe;
uses StatusPort, CRCProbe;
var Results:array[0..{len(EXPECTED)}] of DWord;
    InputText, OutputText:string[16];
    N:byte;
begin
  InputText:='AB';
  N:=15;
  MainStatus:=$25;
  CalcCRC32st(InputText,OutputText,N-8,NeedTestCRC32=1);
  Results[0]:=OutputText[0]; Results[1]:=ReceivedFlag;
  MainStatus:=$40000080;
  CalcCRC32st(InputText,OutputText,Length(InputText),NeedTestCRC32=1);
  Results[2]:=OutputText[0]; Results[3]:=ReceivedFlag;
  MainStatus:=$25;
  CalcCRC32st(InputText,OutputText,2,NeedTestCRC32=0);
  Results[4]:=OutputText[0]; Results[5]:=ReceivedFlag;
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
''',
    }
    for name, body in sources.items():
        (inputs / name).write_bytes(body.replace('\n','\r\n').encode('ascii'))
    return inputs / 'CallProbe.mpas', [inputs / name for name in ('StatusPort.mpas','CRCProbe.mpas')]


def run_native(entry, units):
    with patch.object(native,'WORK',WORK/'native'):
        compiler = native.prepare_native(TARGET)
        out, built = native.build_native(compiler,TARGET,entry,units,libraries=['__Lib_String.emcl'])
    values = native_values(out,built,TARGET,compiler,entry.stem,len(EXPECTED),MARKER)
    assert values == EXPECTED, values
    return {'values': values,'binSha256': built['sha256']}


def main():
    entry, units = fixtures()
    report = {'target': TARGET.name, 'hardwareTested': False,'profiles': {'mPARM': run_native(entry,units)}}
    for profile in ('debug','release'):
        out = WORK / profile
        built = apc.build(entry,units,out,profile,target=TARGET.name)
        values, stats = execute_target(out,entry.stem,len(EXPECTED),MARKER,TARGET,inspect_dtcm=True)
        assert values == EXPECTED,(profile,values)
        report['profiles'][profile] = {'values': values,'binSha256': built['sha256'],'dtcmWrites': stats['dtcmWrites']}
    (apc.ROOT/'reports/sbit-boolean-argument-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
