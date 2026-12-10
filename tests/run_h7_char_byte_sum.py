"""Check ASCII literal plus Byte conversion to Char, including wraparound."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/char-byte-sum'
NAME = 'CharByteSumProbe'
MARKER = 0x600D00B7
EXPECTED = [(48 + index) & 0xFF for index in range(256)] + [55, 50, 53, 57, 48, 4]
SOURCE = f"""program {NAME};
var Results:array[0..262] of DWord;
    Glyph:Char; Index,Hits:Word;
    Value,Divisor:DWord;

function ReadValue(Argument:DWord):DWord;
begin
  Inc(Hits);
  Result:=Argument;
end;

begin
  for Index:=0 to 255 do begin
    Glyph:='0'+Byte(Index);
    Results[Index]:=Byte(Glyph);
  end;
  Value:=7259;
  Divisor:=1000;
  for Index:=0 to 3 do begin
    Glyph:='0'+Byte((ReadValue(Value) div Divisor) mod 10);
    Results[256+Index]:=Byte(Glyph);
    Divisor:=Divisor div 10;
  end;
  Glyph:=#48+Byte(0);
  Results[260]:=Byte(Glyph);
  Results[261]:=Hits;
  Results[262]:={MARKER};
  while true do;
end.
"""


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    native.WORK = WORK / 'native'
    native_target = get_target('STM32H743VI')
    compiler = native.prepare_native(native_target)
    native_out, legacy = native.build_native(
        compiler, native_target, source, [], options=('-SSA', '-O11111114'),
    )
    native_result = native_values(native_out, legacy, native_target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_result == EXPECTED, (native_result[256:], EXPECTED[256:])
    print(native_target.name, len(native_result), 'mPARM results matched', flush=True)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, target)
            assert values == native_result, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'Char arithmetic results matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
