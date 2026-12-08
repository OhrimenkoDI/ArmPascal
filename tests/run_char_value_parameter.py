"""Exercise the Char value-parameter operations used by GOZ-Window Trans485."""

import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
import compare_targets as native
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/char-value-parameter'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D0075
EXPECTED = [255,0,255,72,1,2,0,13,3,0,255,90,4,255,88,0,255]


def fixtures():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    sources = {
        'ProbeReceiver.mpas': '''unit ProbeReceiver;
procedure Run;
function ReadValue(Index:word):dword;
function Trans485(byterw:char):byte;
implementation
var Arh:string[6001];
    State:byte;
    Values:array[0..16] of dword;
function Trans485(byterw:char):byte;
begin
  result:=$FF;
  if byterw='$' then begin State:=0; exit; end else
  if byterw=#13 then begin byterw:=#0; end;
  if State>6000 then exit;
  Arh[State]:=byterw;
  Inc(State);
  if byterw<>#0 then exit;
  result:=State;
end;
procedure Run;
var Original:char;
    InputText:string[4];
    I:word;
begin
  State:=5;
  Values[0]:=Trans485('$'); Values[1]:=State;
  Original:='H';
  Values[2]:=Trans485(Original); Values[3]:=Arh[0]; Values[4]:=State;
  Original:=#13;
  Values[5]:=Trans485(Original); Values[6]:=Arh[1]; Values[7]:=Byte(Original);
  Values[8]:=Trans485(#13); Values[9]:=Arh[2];
  InputText:='AZ'; I:=1;
  Values[10]:=Trans485(InputText[I]); Values[11]:=Arh[3]; Values[12]:=State;
  State:=255;
  Values[13]:=Trans485('X'); Values[14]:=Arh[255]; Values[15]:=State;
  Trans485(#255); Values[16]:=Arh[0];
end;
function ReadValue(Index:word):dword;
begin result:=Values[Index]; end;
end.
''',
        'CharValueProbe.mpas': f'''program CharValueProbe;
uses ProbeReceiver;
var Results:array[0..{len(EXPECTED)}] of DWord;
    K:word;
begin
  Run;
  for K:=0 to {len(EXPECTED)-1} do Results[K]:=ReadValue(K);
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
''',
    }
    for name, body in sources.items():
        (inputs / name).write_bytes(body.replace('\n','\r\n').encode('ascii'))
    return inputs / 'CharValueProbe.mpas', inputs / 'ProbeReceiver.mpas'


def run_native(entry, unit):
    with patch.object(native,'WORK',WORK/'native'):
        compiler = native.prepare_native(TARGET)
        out, built = native.build_native(compiler,TARGET,entry,[unit])
    values = native_values(out,built,TARGET,compiler,entry.stem,len(EXPECTED),MARKER)
    assert values == EXPECTED, values
    return {'values': values,'binSha256': built['sha256']}


def main():
    entry, unit = fixtures()
    report = {'target': TARGET.name, 'hardwareTested': False,'profiles': {'mPARM': run_native(entry,unit)}}
    for profile in ('debug','release'):
        out = WORK / profile
        built = apc.build(entry,[unit],out,profile,target=TARGET.name)
        values, _ = execute_target(out,entry.stem,len(EXPECTED),MARKER,TARGET)
        assert values == EXPECTED,(profile,values)
        report['profiles'][profile] = {'values': values,'binSha256': built['sha256']}
    (apc.ROOT/'reports/char-value-parameter-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
