'''Check separate writable buffers for fixed VAR string literals.'''

import json

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_record_strings import native_values


WORK = apc.ROOT / 'build/fixed-var-string-literals'
NAME = 'FixedVarStringProbe'
MARKER = 0x600D00AE
EXPECTED = [6,4,3,3,90,49,6,0,8,7,90,49,6,4,3,3,90,49]
SOURCE = '''program FixedVarStringProbe;
type TBig=string[12]; TSmall=string[8];
var Results: array[0..18] of DWord;
procedure Observe(Key: Word; var Caption: TBig; var Units: TSmall; var LowText, HighText: TSmall);
var ByteCount: Byte;
begin
  ByteCount:=Length(Caption); Results[Key]:=ByteCount;
  ByteCount:=Length(Units); Results[Key+1]:=ByteCount;
  ByteCount:=Length(LowText); Results[Key+2]:=ByteCount;
  ByteCount:=Length(HighText); Results[Key+3]:=ByteCount;
  LowText[0]:='Z';
  Results[Key+4]:=Byte(LowText[0]);
  Results[Key+5]:=Byte(HighText[0]);
end;
begin
  Observe(0,'Bounds','unit','123','123');
  Observe(6,'Bounds','','12345678','1000000');
  Observe(12,'Bounds','unit','123','123');
  Results[18]:=$600D00AE;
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
    assert native_results==EXPECTED, native_results
    overflow = SOURCE.replace("'1000000'","'1000000.0'").replace(
        "Results[Key+5]:=Byte(HighText[0]);",
        "if Key=6 then Results[Key+5]:=Byte(HighText[8]) "
        "else Results[Key+5]:=Byte(HighText[0]);",
    )
    overflow_source = write(WORK / 'overflow' / (NAME + '.mpas'), overflow)
    legacy.WORK = WORK / 'native-overflow'
    compiler = legacy.prepare_native(target)
    overflow_out, overflow_bin = legacy.build_native(
        compiler, target, overflow_source, [], options=('-SSA', '-O11111114'),
        libraries=('__Lib_String.emcl',),
    )
    overflow_values = native_values(
        overflow_out, overflow_bin, target, compiler, NAME, len(EXPECTED), MARKER,
    )
    assert overflow_values[9]==9 and overflow_values[11]==ord('0'), overflow_values
    images = []
    for name in ('STM32H743VI','STM32H723ZG','STM32F401RC'):
        for profile in ('debug','release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, get_target(name))
            assert values==EXPECTED, (name,profile,values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'fixed VAR results matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': native['sha256'], 'images': images,
        'nativeOverflow': {'values': overflow_values, 'sha256': overflow_bin['sha256']},
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
