"""Check bounded two-byte Char writes and untouched neighboring ARM bytes."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/char-digit-pair'
NAME = 'CharDigitPairProbe'
MARKER = 0x600D00BA
EXPECTED = [
    65 | ((48+value//10) << 8) | ((48+value%10) << 16) | (90 << 24)
    for value in range(256)
] + [171, 205, 65, 53, 55, 90]
SOURCE = f"""program {NAME};
type TEnvelope=record
  Prefix:Byte;
  Text:string[6];
  Suffix:Byte;
end;
var Frame:TEnvelope;
    Buffer:array[3..8] of Char;
    Results:array[0..262] of DWord;
    Index:Word;

procedure Digits(var Destination:Char; Value:Byte);
var P:^Char;
begin
  P:=@Destination;
  P^:='0'+Value div 10;
  Inc(P);
  P^:='0'+Value mod 10;
end;

begin
  Frame.Prefix:=171;
  Frame.Suffix:=205;
  Frame.Text:='ABCDZ';
  for Index:=0 to 255 do begin
    Digits(Frame.Text[1],Byte(Index));
    Results[Index]:=DWord(Frame.Text[0]) or (DWord(Frame.Text[1]) shl 8)
                    or (DWord(Frame.Text[2]) shl 16) or (DWord(Frame.Text[4]) shl 24);
  end;
  Results[256]:=Frame.Prefix;
  Results[257]:=Frame.Suffix;
  Buffer:='A00Z';
  Digits(Buffer[4],57);
  Results[258]:=Byte(Buffer[3]); Results[259]:=Byte(Buffer[4]);
  Results[260]:=Byte(Buffer[5]); Results[261]:=Byte(Buffer[6]);
  Results[262]:={MARKER};
  while true do;
end.
"""


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    native.WORK = WORK / 'native'
    native_target = get_target('STM32H743VI')
    compiler = native.prepare_native(native_target)
    native_out, legacy = native.build_native(
        compiler, native_target, source, [], options=('-SSA', '-O11111114'),
        libraries=('__Lib_String.emcl',),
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
            assert values == native_result, (name, profile, values[256:])
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'bounded digit pair checks passed', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
