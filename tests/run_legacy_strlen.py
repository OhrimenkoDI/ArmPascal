"""Check the legacy StrLen return size, zero termination and bounds on ARM."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/legacy-strlen'
NAME = 'StrLenProbe'
MARKER = 0x600D00B2
EXPECTED = [0, 4, 0xFFFFFFFF, 4, 1, 256, 3, 5, 88, 255]
SOURCE = f"""program {NAME};
const FixedText:string[4]='abc';
var Results:array[0..10] of DWord;
    Text:string[320]; Buffer:array[6] of Char;
function Measure(var Value:string):DWord;
begin Result:=StrLen(Value); end;
begin
  Text:='';
  Results[0]:=StrLen(Text);
  Results[1]:=SizeOf(StrLen(Text));
  Results[2]:=DWord(StrLen(Text)-1);
  Text:='abcd';
  Results[3]:=Measure(Text);
  Text[1]:=0;
  Results[4]:=StrLen(Text);
  Text:='{'A' * 255}';
  Text[255]:=65; Text[256]:=0;
  Results[5]:=Measure(Text);
  Results[6]:=StrLen(FixedText);
  Buffer:='abcde';
  Results[7]:=StrLen(Buffer);
  Text:='abzX'; Text[2]:=0;
  Results[8]:=Text[3];
  if StrLen(Text) < 3 then Results[9]:=255;
  Results[10]:={MARKER};
  while true do;
end.
"""
BOUNDARY = """program StrLenBoundsProbe;
var Results:array[0..1] of DWord; Input:string[4]; Index:Byte;
begin
  for Index:=0 to 4 do Input[Index]:=65;
  Results[0]:=123;
  Results[0]:=StrLen(Input);
  Results[1]:=1611464883;
  while true do;
end.
"""


def write(source, text):
    source.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    return source


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    boundary = write(WORK / 'StrLenBoundsProbe.mpas', BOUNDARY)
    native.WORK = WORK / 'native'
    target = get_target('STM32H743VI')
    compiler = native.prepare_native(target)
    native_out, reference = native.build_native(
        compiler, target, source, [], libraries=('__Lib_String.emcl',),
    )
    native_result = native_values(native_out, reference, target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_result == EXPECTED, (native_result, EXPECTED)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, target)
            assert values == native_result, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'StrLen results matched', flush=True)
    target = get_target('STM32H743VI')
    out = WORK / 'bounds'
    apc.build(boundary, [], out, 'release', target=target.name)
    sentinel, _ = execute_target(out, boundary.stem, 1, 0x600D00B3, target, halt=True)
    assert sentinel == [123], sentinel
    (WORK / 'results.json').write_text(json.dumps({
        'values': native_result, 'nativeSha256': reference['sha256'], 'images': images,
        'unterminated': {'halted': True, 'resultUnchanged': sentinel == [123]},
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
