"""Compare every ByteToHex value and surrounding bytes on F767 ARM binaries."""

import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
import compare_targets as native
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/byte-to-hex'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D007A
EXPECTED = [value for i in range(256) for value in (ord(f'{i:02X}'[0]),ord(f'{i:02X}'[1]),0,33,33,0)]
EXPECTED += list(b'DEADBEEF\0')


def fixtures():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    main = inputs/'ByteHexProbe.mpas'
    short = inputs/'ByteHexShort.mpas'
    source = f'''program ByteHexProbe;
var Results:array[0..{len(EXPECTED)}] of DWord;
    Payload:Byte;
    PointerValue:^Byte;
    OutputText:string[5];
    WideOutput:string[8];
    I,J,Position:Word;
begin
  PointerValue:=@Payload;
  Position:=0;
  for I:=0 to 255 do begin
    Payload:=Byte(I);
    OutputText:='!!!!!';
    ByteToHex(PointerValue^,OutputText);
    for J:=0 to 5 do begin
      Results[Position]:=OutputText[J];
      Inc(Position);
    end;
  end;
  LongWordToHex($DEADBEEF,WideOutput);
  for J:=0 to 8 do begin
    Results[Position]:=WideOutput[J];
    Inc(Position);
  end;
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
'''
    short_source = f'''program ByteHexShort;
var Results:array[0..2] of DWord;
    OutputText:string[1];
procedure Convert(var TextValue:string);
begin ByteToHex(2,TextValue); end;
begin
  Results[0]:=17;
  Convert(OutputText);
  Results[1]:=1;
  Results[2]:=${MARKER:08X};
  while true do;
end.
'''
    for path,text in ((main,source),(short,short_source)):
        path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    return main,short


def run_native(entry):
    with patch.object(native,'WORK',WORK/'native'):
        compiler = native.prepare_native(TARGET)
        out,built = native.build_native(compiler,TARGET,entry,[])
    values = native_values(out,built,TARGET,compiler,entry.stem,len(EXPECTED),MARKER)
    assert values==EXPECTED,next((i,a,b) for i,(a,b) in enumerate(zip(EXPECTED,values)) if a!=b)
    return {'values':len(values),'binSha256':built['sha256']}


def main():
    entry,short = fixtures()
    tests = {'mPARM':run_native(entry)}
    for profile in ('debug','release'):
        out = WORK/profile
        built = apc.build(entry,[],out,profile,target=TARGET.name)
        values,_ = execute_target(out,entry.stem,len(EXPECTED),MARKER,TARGET)
        assert values==EXPECTED,(profile,values)
        too_small = WORK/(profile+'-short')
        apc.build(short,[],too_small,profile,target=TARGET.name)
        short_values,_ = execute_target(too_small,short.stem,2,MARKER,TARGET,halt=True)
        assert short_values==[17,0],(profile,short_values)
        tests[profile] = {'values':len(values),'binSha256':built['sha256'],'shortBufferHalted':True}
    report = {'target':TARGET.name,'hardwareTested':False,'profiles':tests}
    (apc.ROOT/'reports/byte-to-hex-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
