"""Check nested numeric string indexes and two-argument Char results on ARM."""

import json

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_record_strings import native_values


WORK = apc.ROOT / 'build/char-calls-and-indexes'
NAME = 'CharCallsProbe'
MARKER = 0x600D00A3
COUNT = 768
SOURCE = '''program CharCallsProbe;
var Results: array[0..768] of DWord;
    Buf: String[40];
    ProbeCharValue: Char;
    ProbeIndex, ProbeSubindex, ProbePosition: Word;
    ProbeByte, ProbeXor: Byte;
function SelectChar(HighPart: Byte; LowPart: Byte): Char;
var SelectedByte: Byte;
begin
  SelectedByte := HighPart*16+LowPart;
  Result := Char(SelectedByte);
end;
function ReadChar(Value: Char; var Output: Byte): Boolean;
begin
  Output := Byte(Value);
  ProbeXor := ProbeXor xor Value;
  Result := true;
end;
begin
  Buf := '........................................';
  for ProbeIndex := 0 to 255 do begin
    ProbeSubindex := 9 + (ProbeIndex and 15);
    ProbePosition := 5+(ProbeSubindex-9)*2;
    Buf[ProbePosition] := Byte(ProbeIndex);
    ProbeXor := $A5;
    if not ReadChar(Buf[5+(ProbeSubindex-9)*2], ProbeByte) then ProbeByte := 0;
    ProbeCharValue := SelectChar(Byte(ProbeIndex shr 4), Byte(ProbeIndex and 15));
    Results[ProbeIndex*3] := ProbeByte;
    Results[ProbeIndex*3+1] := Byte(ProbeCharValue);
    Results[ProbeIndex*3+2] := ProbeXor;
  end;
  Results[768] := $600D00A3;
  while true do;
end.
'''


def main():
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    target = get_target('STM32H743VI')
    legacy.WORK = WORK / 'native'
    compiler = legacy.prepare_native(target)
    native_out, native = legacy.build_native(compiler, target, source, [], options=('-SSA', '-O11111114'))
    expected = [n for c in range(256) for n in (c, c, 0xA5 ^ c)]
    native_results = native_values(native_out, native, target, compiler, NAME, COUNT, MARKER)
    # This mPARM optimization puts the low nibble in both argument registers.
    native_expected = [n for c in range(256) for n in (c, (c & 15)*17, 0xA5 ^ c)]
    assert native_results == native_expected
    assert sum(a!=b for a,b in zip(native_results,expected)) == 240
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, COUNT, MARKER, get_target(name))
            assert values == expected, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, COUNT, 'Char values matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': expected, 'nativeValues': native_results, 'nativeSha256': native['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
