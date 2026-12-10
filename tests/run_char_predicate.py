'''Check Boolean functions with a single Char parameter on every byte.'''

import json

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_record_strings import native_values


WORK = apc.ROOT / 'build/char-predicate'
NAME = 'CharPredicateProbe'
MARKER = 0x600D00AD
EXPECTED = [
    (3 if 48<=element<=57 else 0) | (4 if 128<=element<224 else 0)
    for element in range(256)
]
SOURCE = '''program CharPredicateProbe;
type TPayload = record TextBytes: string[8]; end;
var Payload: TPayload;
    PositionOfByte, TestValue: Word;
    Flags: Byte;
    Results: array[0..256] of DWord;
function IsDigit(InputByte: Char): Boolean;
begin
  Result := (InputByte >= '0') and (InputByte <= '9');
end;
function IsExtendedByte(InputByte: Char): Boolean;
begin
  Result := (InputByte >= #128) and (InputByte < #224);
end;
begin
  PositionOfByte := 1;
  for TestValue := 0 to 255 do begin
    Payload.TextBytes[2] := Byte(TestValue);
    Flags := 0;
    if IsDigit(Payload.TextBytes[2]) then Flags := Flags or 1;
    if IsDigit(Payload.TextBytes[PositionOfByte+1]) then Flags := Flags or 2;
    if IsExtendedByte(Payload.TextBytes[PositionOfByte+1]) then Flags := Flags or 4;
    Results[TestValue] := Flags;
  end;
  Results[256] := $600D00AD;
  while true do;
end.
'''


def main():
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    target = get_target('STM32H743VI')
    legacy.WORK = WORK / 'native'
    compiler = legacy.prepare_native(target)
    native_out, native = legacy.build_native(
        compiler, target, source, [], options=('-SSA', '-O11111114'),
    )
    native_results = native_values(native_out, native, target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_results==EXPECTED
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, get_target(name))
            assert values==EXPECTED, (name,profile,values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'Char predicate results matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': native['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
