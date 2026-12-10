"""Run read-only VAR string literals with scalar and record parameters."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/readonly-string-literal'
NAME = 'ReadOnlyLiteralProbe'
MARKER = 0x600D00C9
EXPECTED = [75, 1, 76, 0, 82, 46, 78, 0, 42]
SOURCE = """program ReadOnlyLiteralProbe;
type TCountPair=record Count:DWord; end;
var TextOut:string[32];
    Sample:TCountPair;
    Calls:DWord;
    Results:array[0..9] of DWord;

function ActualValue:Real;
begin
  Inc(Calls);
  Result:=0.75;
end;

procedure Save(var Key:string; Value:Real);
begin
  TextOut:=Key;
  if Value=0.75 then Results[0]:=75;
end;

procedure SavePair(var Prefix:string; var Pair:TCountPair);
begin
  TextOut:=Prefix+'.N';
  Inc(Pair.Count);
end;

begin
  Save('Level',ActualValue());
  Results[1]:=Calls; Results[2]:=TextOut[0]; Results[3]:=TextOut[5];
  Sample.Count:=41;
  SavePair('Row',Sample);
  Results[4]:=TextOut[0]; Results[5]:=TextOut[3];
  Results[6]:=TextOut[4]; Results[7]:=TextOut[5]; Results[8]:=Sample.Count;
  Results[9]:=$600D00C9;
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
            print(name, profile, len(values), 'read-only string literals matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
