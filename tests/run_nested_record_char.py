"""Check byte layout for strings in literal-indexed record array elements."""

import json

import apc
from arm_emulator import execute_target
from compat.targets import get_target


WORK = apc.ROOT / 'build/nested-record-char'
NAME = 'NestedRecordCharProbe'
MARKER = 0x600D0074
TARGET = get_target('STM32F767ZI')
PROGRAM = '''program NestedRecordCharProbe;
type THeader = array[1..7] of Char;
     TPacket = record Head:THeader; Guard:Byte; end;
     TBank = record Items:array[1..4] of TPacket; end;
var Bank:TBank; Results:array[0..6] of DWord;
begin
  Bank.Items[4].Guard := $A5;
  Bank.Items[1].Head := '1234567';
  Bank.Items[4].Head := 'QWERTYU';
  Bank.Items[4].Head := 'AB';
  Results[0] := Byte(Bank.Items[4].Head[1]);
  Results[1] := Byte(Bank.Items[4].Head[2]);
  Results[2] := Byte(Bank.Items[4].Head[3]);
  Results[3] := Byte(Bank.Items[4].Head[4]);
  Results[4] := Byte(Bank.Items[1].Head[7]);
  Results[5] := Bank.Items[4].Guard;
  Results[6] := $600D0074;
  while true do;
end.
'''


def main():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    source = inputs / (NAME+'.mpas')
    source.write_bytes(PROGRAM.replace('\n','\r\n').encode('ascii'))
    report = {}
    for profile in ('debug','release'):
        output = WORK / profile
        result = apc.build(source,[],output,profile,target=TARGET.name)
        values,_ = execute_target(output,NAME,6,MARKER,TARGET)
        assert values == [65,66,0,82,55,0xA5], values
        report[profile] = {'flashBytes':result['flashBytes'],'values':values,'sha256':result['sha256']}
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report)


if __name__ == '__main__':
    main()
