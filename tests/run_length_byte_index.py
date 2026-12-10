'''Check that Length compares an index to the full sum, including at Byte overflow.'''

import json

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_record_strings import native_values


WORK = apc.ROOT / 'build/length-byte-index'
NAME = 'LengthByteIndexProbe'
MARKER = 0x600D00A8
LENGTHS = (0, 8, 17, 255, 260)
COUNT = len(LENGTHS)*256
INSTRUCTION_LIMIT = 12_000_000
SOURCE = '''program LengthByteIndexProbe;
var ProbeText: string[300];
    Results: array[0..1280] of DWord;
    K,J,Count,EndOfText: Word;
function Signs(Offset: Byte): Byte;
begin
  Result := 0;
  if Length(ProbeText) > 7+Offset then Result := Result+1;
  if Length(ProbeText) > Offset+7 then Result := Result+2;
  if 7+Offset < Length(ProbeText) then Result := Result+4;
  if Offset+7 < Length(ProbeText) then Result := Result+8;
end;
begin
  K:=0;
  for Count := 0 to 4 do begin
    for J:=0 to 270 do ProbeText[J]:='A';
    case Count of
      0: EndOfText:=0;
      1: EndOfText:=8;
      2: EndOfText:=17;
      3: EndOfText:=255;
      4: EndOfText:=260;
    end;
    ProbeText[EndOfText]:=#0;
    for J:=0 to 255 do begin
      Results[K]:=Signs(Byte(J));
      Inc(K);
    end;
  end;
  Results[1280]:=$600D00A8;
  while true do;
end.
'''


def expected_values(*, wrap):
    values = []
    for length in LENGTHS:
        for index in range(256):
            bound = 7+index
            if wrap:
                bound &= 255
            values.append(15 if length>bound else 0)
    return values


def main():
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    target = get_target('STM32H743VI')
    legacy.WORK = WORK / 'native'
    compiler = legacy.prepare_native(target)
    native_out, native = legacy.build_native(
        compiler, target, source, [], options=('-SSA', '-O11111114'),
        libraries=('__Lib_String.emcl',),
    )
    native_results = native_values(
        native_out, native, target, compiler, NAME, COUNT, MARKER,
        instruction_limit=INSTRUCTION_LIMIT,
    )
    assert native_results == expected_values(wrap=True)
    expected = expected_values(wrap=False)
    divergences = [
        {'length': LENGTHS[i//256], 'index': i%256, 'mparm': right, 'armPascal': left}
        for i, (left,right) in enumerate(zip(expected,native_results)) if left!=right
    ]
    assert len(divergences)==24
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            actual,_ = execute_target(
                out, NAME, COUNT, MARKER, get_target(name), instruction_limit=INSTRUCTION_LIMIT,
            )
            assert actual == expected, (name,profile)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(actual), 'length bounds matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': expected, 'divergences': divergences,
        'nativeSha256': native['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
