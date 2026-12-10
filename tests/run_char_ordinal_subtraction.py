"""Check all byte values through ASCII-literal subtraction on ARM."""

import json

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_record_strings import native_values


WORK = apc.ROOT / 'build/char-ordinal-subtraction'
NAME = 'CharSubtractionProbe'
MARKER = 0x600D00A2
COUNT = 256 * 3
SOURCE = '''program CharSubtractionProbe;
var Results: array[0..768] of DWord;
    I, J: Word;
function Offset(C: Char): Byte;
begin Result := C - '0'; end;
function UpperOffset(C: Char): Byte;
begin Result := C - 'A' + 10; end;
function LowerOffset(C: Char): LongInt;
begin Result := C - 'a' + 10; end;
begin
  for I := 0 to 255 do begin
    J:=I*3;
    Results[J]:=Offset(Char(Byte(I)));
    Results[J+1]:=UpperOffset(Char(Byte(I)));
    Results[J+2]:=DWord(LowerOffset(Char(Byte(I))));
  end;
  Results[768]:=$600D00A2;
  while true do;
end.
'''


def main():
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    target = get_target('STM32H743VI')
    legacy.WORK = WORK / 'native'
    compiler = legacy.prepare_native(target)
    native_out, native = legacy.build_native(compiler, target, source, [], options=('-SSA', '-O11111114'))
    native_results = native_values(native_out, native, target, compiler, NAME, COUNT, MARKER)
    expected = [n for c in range(256) for n in ((c-48) & 255, (c-65+10) & 255, (c-97+10) & 0xFFFFFFFF)]
    native_expected = [n for c in range(256)
                       for n in ((c-48) & 255, (c-65+10) & 255, ((c-97) & 65535)+10)]
    assert native_results == native_expected, next((i,a,b) for i,(a,b) in enumerate(zip(native_results, native_expected)) if a!=b)
    assert sum(a!=b for a,b in zip(native_results,expected)) == 97
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, COUNT, MARKER, get_target(name))
            assert values == expected, (name, profile)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, COUNT, 'Char subtraction values matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': expected, 'nativeValues': native_results, 'nativeSha256': native['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
