'''Check element concatenation including zero, high bytes, and source aliases.'''

import json

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_record_strings import native_values


WORK = apc.ROOT / 'build/indexed-concat'
NAME = 'IndexedConcatProbe'
MARKER = 0x600D00AC
EXPECTED = [
    0x02007A7A if element==0 else 0x05000000 | element<<16 | suffix
    for suffix in (0x595A,0x5253)
    for element in range(256)
] + [0x0647414A,0x0647414A]
SOURCE = '''program IndexedConcatProbe;
type TText = string[19];
var InputText, OutputText : TText;
    Results: array[0..514] of DWord;
    Offset: Word;
function Describe(var Text: TText): DWord;
var TextLength: Byte;
begin
  TextLength := Length(Text);
  Result := (DWord(TextLength) shl 24) or (DWord(Byte(Text[2])) shl 16)
            or (DWord(Byte(Text[3])) shl 8) or Byte(Text[4]);
end;
procedure Reorder(var Dest, Source: TText);
begin
  Dest := 'HI'+Source[6]+Source[0]+'JK';
end;
begin
  for Offset:=0 to 255 do begin
    InputText := 'ABCDEFGH';
    InputText[2] := Byte(Offset);
    OutputText := 'zzzzzzzz';
    OutputText := 'PX'+InputText[2]+'YZ';
    Results[Offset] := Describe(OutputText);
    OutputText := 'XY';
    OutputText := OutputText+InputText[2]+'RS';
    Results[256+Offset] := Describe(OutputText);
  end;
  OutputText := 'ABCDEFGH';
  Reorder(OutputText, OutputText);
  Results[512] := Describe(OutputText);
  OutputText := 'ABCDEFGH';
  OutputText := 'HI'+OutputText[6]+OutputText[0]+'JK';
  Results[513] := Describe(OutputText);
  Results[514] := $600D00AC;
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
        libraries=('__Lib_String.emcl',),
    )
    native_results = native_values(native_out, native, target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_results==EXPECTED
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, stats = execute_target(out, NAME, len(EXPECTED), MARKER, get_target(name))
            assert values==EXPECTED, (name,profile,[(i,v,e) for i,(v,e) in enumerate(zip(values,EXPECTED)) if v!=e][:8])
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256'],
                           'stackBytes': stats['observedStackBytes']})
            print(name, profile, len(values), 'indexed concatenation results matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': native['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
