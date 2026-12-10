"""Run fixed string result appends from a Char function."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/char-result-append'
NAME = 'CharResultAppendProbe'
MARKER = 0x600D00C2
EXPECTED = [48, 49, 65, 66, 67, 68, 69, 70, 0, 8, 82, 70, 0, 10, 82, 48, 0]
SOURCE = """program CharResultAppendProbe;
var Calls: DWord;
    Reading: string[8];
    OutputIndex, Offset: Byte;
    Results: array[0..17] of DWord;

function Digit(Value: Byte): Char;
begin
  Inc(Calls);
  if Value=16 then
    Result:=#0
  else if Value<10 then
    Result:=Char(Byte('0')+Value)
  else
    Result:=Char(Byte('A')+Value-10);
end;

function Render(Value: DWord): string[8];
var ShiftBits, DigitValue: Byte;
begin
  Result:='';
  ShiftBits:=28;
  while ShiftBits<32 do begin
    DigitValue:=Byte((Value shr ShiftBits) and $0F);
    Result:=Result+Digit(DigitValue);
    if ShiftBits=0 then exit;
    ShiftBits:=ShiftBits-4;
  end;
end;

function WithZero(Value: Byte): string[8];
begin
  Result:='R';
  Result:=Result+Digit(Value);
  if Value=16 then Result:=Result+Digit(15);
end;

begin
  Reading:=Render($01ABCDEF);
  for OutputIndex:=0 to 8 do Results[OutputIndex]:=Reading[OutputIndex];
  Results[9]:=Calls;
  Offset:=16;
  Reading:=WithZero(Offset);
  for OutputIndex:=0 to 2 do Results[10+OutputIndex]:=Reading[OutputIndex];
  Results[13]:=Calls;
  Reading:=WithZero(0);
  for OutputIndex:=0 to 2 do Results[14+OutputIndex]:=Reading[OutputIndex];
  Results[17]:=$600D00C2;
  while true do;
end.
"""


def write(source, data):
    source.write_bytes(data.replace('\n','\r\n').encode('ascii'))
    return source


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    units = []
    native.WORK = WORK / 'native'
    native_target = get_target('STM32H743VI')
    compiler = native.prepare_native(native_target)
    native_out, legacy = native.build_native(
        compiler, native_target, source, units, options=('-SSA', '-O11111114'),
    )
    native_result = native_values(native_out, legacy, native_target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_result == EXPECTED, (native_result, EXPECTED)
    print(native_target.name, len(native_result), 'mPARM results matched', flush=True)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, units, out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, target)
            assert values == native_result, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'Char result appends matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
