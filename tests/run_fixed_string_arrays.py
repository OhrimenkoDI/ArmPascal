"""Compare fixed string array layout and element operations on ARM and mPARM."""

import json

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_record_strings import native_values


WORK = apc.ROOT / 'build/fixed-string-arrays'
NAME = 'FixedStringArraysProbe'
MARKER = 0x600D00A5
EXPECTED = [36, 9, 9, 1, 90, 0, 5, 97, 82, 0, 4, 76, 5, 82, 1, 112]
SOURCE = '''program FixedStringArraysProbe;
type TProbeName = string[8];
     TProbeAlias = TProbeName;
const FirstSlot = 2;
      LastSlot = FirstSlot+4-1;
var SlotText: array[FirstSlot..LastSlot] of TProbeAlias;
    Results: array[0..16] of DWord;
    FlatText: string[12];
    ProbeSlot: Word;
procedure SetFixed(var FixedValue: TProbeName);
begin
  FixedValue := 'Z';
end;
procedure SetOpen(var OpenValue: string);
begin
  OpenValue[0] := 'R';
  OpenValue[1] := #0;
end;
begin
  SlotText[FirstSlot] := 'LEFT';
  SlotText[LastSlot] := 'RIGHT';
  ProbeSlot := 3;
  SlotText[ProbeSlot] := 'alpha';
  SlotText[4] := SlotText[ProbeSlot];
  SetFixed(SlotText[ProbeSlot]);
  FlatText := SlotText[4];
  Results[0] := SizeOf(SlotText);
  Results[1] := SizeOf(SlotText[ProbeSlot]);
  Results[2] := DWord(@SlotText[4]) - DWord(@SlotText[3]);
  Results[3] := Length(SlotText[ProbeSlot]);
  Results[4] := Byte(SlotText[ProbeSlot][0]);
  Results[5] := Byte(SlotText[ProbeSlot][1]);
  Results[6] := Length(FlatText);
  Results[7] := Byte(FlatText[0]);
  ProbeSlot := 4;
  SetOpen(SlotText[ProbeSlot]);
  Results[8] := Byte(SlotText[ProbeSlot][0]);
  Results[9] := Byte(SlotText[ProbeSlot][1]);
  Results[10] := Length(SlotText[FirstSlot]);
  Results[11] := Byte(SlotText[FirstSlot][0]);
  Results[12] := Length(SlotText[LastSlot]);
  Results[13] := Byte(SlotText[LastSlot][0]);
  Results[14] := Length(SlotText[ProbeSlot]);
  ProbeSlot := 1;
  if ProbeSlot < Length(FlatText) then Results[ProbeSlot+14] := Byte(FlatText[2]);
  Results[16] := $600D00A5;
  while true do;
end.
'''


def main():
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    target = get_target('STM32H743VI')
    legacy.WORK = WORK / 'native'
    compiler = legacy.prepare_native(target)
    native_out, native = legacy.build_native(compiler, target, source, [], options=('-SSA', '-O11111114'), libraries=('__Lib_String.emcl',))
    native_results = native_values(native_out, native, target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_results == EXPECTED, native_results
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, get_target(name))
            assert values == EXPECTED, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'array layout and string results matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': native['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
