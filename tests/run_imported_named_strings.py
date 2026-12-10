'''Check storage imported through a public fixed-string alias chain.'''

import json

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_record_strings import native_values


WORK = apc.ROOT / 'build/imported-named-strings'
NAME = 'ImportedStringProbe'
MARKER = 0x600D00AF
EXPECTED = [9,5,69,68,65,5,0,66,75,0]
STORE = '''unit SharedTextStore;
const CaptionCapacity=8;
type TBaseText=string[CaptionCapacity];
     TCaption=TBaseText;
var SharedCaption:TCaption;
procedure Decorate(var Text:TCaption);
implementation
procedure Decorate(var Text:TCaption);
begin
  Text[0]:='D';
end;
end.
'''
SOURCE = '''program ImportedStringProbe;
uses SharedTextStore;
var LocalText:TCaption;
    Results:array[0..10] of DWord;
begin
  SharedCaption:='ABCDE';
  LocalText:=SharedCaption;
  Results[0]:=SizeOf(SharedCaption);
  Results[1]:=Length(SharedCaption);
  Results[2]:=Byte(LocalText[4]);
  Decorate(SharedCaption);
  Results[3]:=Byte(SharedCaption[0]);
  Results[4]:=Byte(LocalText[0]);
  Results[5]:=Length(SharedCaption);
  SharedCaption:='';
  Results[6]:=Length(SharedCaption);
  Results[7]:=Byte(SharedCaption[1]);
  SharedCaption:='ABCDEFGK';
  Results[8]:=Byte(SharedCaption[7]);
  Results[9]:=Byte(SharedCaption[8]);
  Results[10]:=$600D00AF;
  while true do;
end.
'''


def main():
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    unit = write(WORK / 'SharedTextStore.mpas', STORE)
    target = get_target('STM32H743VI')
    legacy.WORK = WORK / 'native'
    compiler = legacy.prepare_native(target)
    native_out, native = legacy.build_native(
        compiler, target, source, [unit], options=('-SSA', '-O11111114'),
        libraries=('__Lib_String.emcl',),
    )
    native_results = native_values(native_out, native, target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_results==EXPECTED, native_results
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [unit], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, get_target(name))
            assert values==EXPECTED, (name,profile,values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'imported string results matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': native['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
