"""Compare all Byte inputs in a self append of a numeric Chr expression."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/numeric-chr-appends'
NAME = 'NumericChrProbe'
MARKER = 0x600D00C5
EXPECTED = [value for index in range(256) for value in ((48+index) & 255, 1 if index==208 else 2)]
SOURCE = """program NumericChrProbe;
var TextData:string[4];
    Octet:Byte;
    OffsetWord, TextLength:Word;
    Results:array[0..512] of DWord;

begin
  for OffsetWord:=0 to 255 do begin
    Octet:=Byte(OffsetWord);
    TextData:='A';
    TextData:=TextData+Chr(48+Octet);
    Results[OffsetWord*2]:=TextData[1];
    TextLength:=Length(TextData);
    Results[OffsetWord*2+1]:=TextLength;
  end;
  Results[512]:=$600D00C5;
  while true do;
end.
"""


def write(source, data):
    source.write_bytes(data.replace('\n','\r\n').encode('ascii'))
    return source


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    units = []
    native.WORK = WORK / 'native'
    native_target = get_target('STM32H743VI')
    compiler = native.prepare_native(native_target)
    native_out, legacy = native.build_native(
        compiler, native_target, source, units, options=('-SSA', '-O11111114'), libraries=('__Lib_String.emcl',),
    )
    native_result = native_values(native_out, legacy, native_target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_result == EXPECTED, (native_result, EXPECTED)
    print(native_target.name, len(native_result), 'mPARM results matched', flush=True)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, units, out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, target)
            assert values == native_result, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'numeric Chr appends matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
