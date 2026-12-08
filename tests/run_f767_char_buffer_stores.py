"""Compare GOZ-Window-style byte stores and native Word index arithmetic."""

import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
import compare_targets as native
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/f767-char-buffer-stores'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D0079
EXPECTED = [64,255,89,42,88,13,89,0]


def fixture():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    entry = inputs/'StoresProbe.mpas'
    source = f'''program StoresProbe;
var Results:array[0..{len(EXPECTED)}] of DWord;
    CharBuffer:array[8] of Char;
    SourceText:string[4];
    Offset:Word;
begin
  SourceText:='XY';
  CharBuffer[0]:='@';
  Results[0]:=Byte(CharBuffer[0]);
  Offset:=1;
  CharBuffer[Offset]:=#255;
  Results[1]:=Byte(CharBuffer[1]);
  CharBuffer[2]:=SourceText[1];
  Results[2]:=Byte(CharBuffer[2]);
  CharBuffer[3]:=Byte('*');
  Results[3]:=Byte(CharBuffer[3]);
  Offset:=65535;
  CharBuffer[Offset+1]:=SourceText[0];
  Results[4]:=Byte(CharBuffer[0]);
  Offset:=65531;
  CharBuffer[Offset+8]:=#13;
  Results[5]:=Byte(CharBuffer[3]);
  Offset:=2;
  CharBuffer[Offset+3]:=SourceText[1];
  Results[6]:=Byte(CharBuffer[5]);
  Results[7]:=Byte(CharBuffer[4]);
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
    (apc.ROOT/'reports/f767-char-buffer-stores-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
