"""Run byte-array pointers with local storage and explicit lower bounds."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/local-array-pointers'
NAME = 'LocalArrayPointerProbe'
MARKER = 0x600D00C3
EXPECTED = [17, 85, 0x55443322, 171, 29, 75, 17, 34, 171]
SOURCE = """program LocalArrayPointerProbe;
var RawPayload: array[0..6] of Byte;
    Results: array[0..9] of DWord;
    CopyValue: DWord;
    Offset: Byte;

procedure ReadPacket(Payload:^Byte);
var View: ^array[0..4] of Byte;
begin
  View:=Payload;
  Results[0]:=View^[0];
  Results[1]:=View^[4];
  memcpy(^Byte(@CopyValue), ^Byte(@View^[1]), 4);
  Results[2]:=CopyValue;
  View^[2]:=171;
end;

function ReadRanged(Payload:^Byte; Index:Byte):Byte;
var View: ^array[3..5] of Byte;
begin
  View:=Payload;
  Result:=View^[Index];
end;

begin
  RawPayload[0]:=29;
  RawPayload[1]:=17; RawPayload[2]:=34; RawPayload[3]:=51;
  RawPayload[4]:=68; RawPayload[5]:=85;
  RawPayload[6]:=75;
  ReadPacket(@RawPayload[1]);
  Results[3]:=RawPayload[3];
  Results[4]:=RawPayload[0];
  Results[5]:=RawPayload[6];
  for Offset:=3 to 5 do
    Results[3+Offset]:=ReadRanged(@RawPayload[1],Offset);
  Results[9]:=$600D00C3;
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
        compiler, native_target, source, units, options=('-SSA', '-O11111114'), libraries=('__Lib_String.emcl',),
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
            print(name, profile, len(values), 'local array pointer results matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
