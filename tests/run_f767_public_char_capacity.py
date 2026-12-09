"""Exercise a Char buffer sized by a constant after an interface routine header."""

import json

import apc
from arm_emulator import execute_target
from compat.targets import get_target
from run_dma_config import write


WORK = apc.ROOT / 'build/f767-public-char-capacity'
TARGET = get_target('STM32F767ZI')
NAME, MARKER = 'PublicCharCapacityProbe', 0x600D0071
UNIT = '''unit BufferUnit;
procedure Init;
const Count=136;
function BufferBytes:DWord;
function FirstByte:Byte;
function LastByte:Byte;
implementation
var Storage:array[Count+10] of Char;
procedure Init;
begin
  Storage[0]:=17;
  Storage[146]:=203;
end;
function BufferBytes:DWord;
begin result:=SizeOf(Storage); end;
function FirstByte:Byte;
begin result:=Byte(Storage[0]); end;
function LastByte:Byte;
begin result:=Byte(Storage[146]); end;
end.
'''
PROGRAM = '''program PublicCharCapacityProbe;
uses BufferUnit;
var Results: array[0..3] of DWord;
begin
  Init;
  Results[0]:=BufferBytes;
  Results[1]:=FirstByte;
  Results[2]:=LastByte;
  Results[3]:=$600D0071;
  while true do;
end.
'''


def main():
    directory = WORK / 'inputs'
    directory.mkdir(parents=True,exist_ok=True)
    source = write(directory / f'{NAME}.mpas',PROGRAM)
    unit = write(directory / 'BufferUnit.mpas',UNIT)
    records = {}
    for profile in ('debug','release'):
        out = WORK / profile
        built = apc.build(source,[unit],out,profile,target=TARGET.name)
        values,_ = execute_target(out,NAME,3,MARKER,TARGET)
        assert values == [147,17,203], (profile,values)
        stat = json.loads((out / 'build-statistics.json').read_bytes())
        buffer, = (var for var in stat['variables'] if var['name'].endswith('_$$_STORAGE'))
        assert buffer['bytes'] == 147
        records[profile] = {'flashBytes':built['flashBytes'], 'sha256':built['sha256'],
                            'bufferBytes':buffer['bytes'], 'firstByte':values[1], 'lastByte':values[2]}
        print(profile,values,'public constant, allocation and endpoint reads passed')
    (WORK / 'results.json').write_text(json.dumps(records,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
