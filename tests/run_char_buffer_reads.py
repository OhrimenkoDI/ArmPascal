"""Check separator comparison, Char pointer copying and ordinal subtraction."""

import json

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_record_strings import native_values


WORK = apc.ROOT / 'build/char-buffer-reads'
NAME = 'CharBufferReadProbe'
MARKER = 0x600D00A4
COUNT = 256 * 7
SOURCE = '''program CharBufferReadProbe;
type TMark = record Status: Char; end;
     TEnvelope = record Mark: TMark; end;
var Results: array[0..1792] of DWord;
    TaggedValue: TEnvelope;
    Buf: array[2..6] of Char;
    Dest: array[0..4] of Byte;
    ProbeIndex, ResultIndex: Word;
    ProbeByte: Byte;
    ProbeDelta: LongInt;
procedure CopyChar(OutCursor:^Char; SourceIndex:Word);
begin
  OutCursor^ := #0;
  Inc(OutCursor);
  OutCursor^ := Buf[SourceIndex];
end;
function MatchTag(FirstChar:Char; MiddleChar:Char; FinalChar:Char):Boolean;
begin
  Result := (Buf[2] = FirstChar) and (MiddleChar = Buf[3]) and (Buf[5] = FinalChar);
end;
begin
  Buf[2] := 'A';
  Buf[3] := 'B';
  Dest[0] := 165;
  Dest[3] := 90;
  for ProbeIndex := 0 to 255 do begin
    ProbeByte := Byte(ProbeIndex);
    Buf[5] := Char(ProbeByte);
    CopyChar(@Dest[1],5);
    ProbeDelta := Buf[5] - '0';
    ResultIndex := ProbeIndex*7;
    Results[ResultIndex] := Byte(Dest[1]);
    Results[ResultIndex+1] := Byte(Dest[2]);
    Results[ResultIndex+2] := DWord(ProbeDelta);
    if Buf[5] = ',' then Results[ResultIndex+3] := 1;
    Results[ResultIndex+4] := Byte(Dest[0])*256+Byte(Dest[3]);
    if MatchTag('A','B',#224) then Results[ResultIndex+5] := 1;
    TaggedValue.Mark.Status := Char(ProbeByte);
    if (#128 <= TaggedValue.Mark.Status) and (TaggedValue.Mark.Status >= #128) then
      Results[ResultIndex+6] := 1;
  end;
  Results[1792] := $600D00A4;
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
    expected = [n for c in range(256) for n in (0, c, (c-48) & 0xFFFFFFFF, int(c==44), 0xA55A, int(c==224), int(c>=128))]
    differences = [(i, got, want) for i,(got,want) in enumerate(zip(native_results,expected)) if got!=want]
    assert differences == [(c*7+2, (c-48) & 0xFFFF, (c-48) & 0xFFFFFFFF)
                           for c in range(48)], differences[:10]
    print('mPARM ordinal differences:',len(differences),differences[:2],flush=True)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, COUNT, MARKER, get_target(name))
            assert values == expected, next((i,a,b) for i,(a,b) in enumerate(zip(values,expected)) if a!=b)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, COUNT, 'Char buffer results matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': expected, 'nativeDifferences': differences, 'nativeSha256': native['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
