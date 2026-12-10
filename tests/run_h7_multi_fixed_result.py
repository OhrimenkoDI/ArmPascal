"""Check mixed-value argument calls to fixed string results on ARM."""
import json
from unittest.mock import patch

import apc
import compare_targets as native
import arm_emulator as emulator
from compat.targets import get_target
from run_fpu_modes import vfpv3_model
from run_record_strings import native_values


WORK = apc.ROOT / 'build/multi-fixed-result'
NAME = 'MultiFixedResultProbe'
MARKER = 0x600D00B6
EXPECTED = [82, 65, 66, 0, 76, 0, 91, 82, 66, 67, 93, 0, 80, 82, 67, 68, 0, 78, 0, 4]
NATIVE_EXPECTED = [82, 65, 0, 0, 76, 0, 91, 82, 66, 93, 0, 0, 80, 82, 67, 0, 0, 78, 0, 4]
SOURCE = f"""program {NAME};
uses MixedResults;
var Results:array[0..20] of DWord;
    Text:string[8]; Amount:Extended;

function Local(varDummy:Word; Value:Extended):string[2];
begin
  Result:='L';
  if (varDummy=1) and (Value>=0.0) then Result:=Result+'1';
end;

begin
  Amount:=1.5;
  Text:=Render(Amount,65,66);
  Results[0]:=Text[0]; Results[1]:=Text[1]; Results[2]:=Text[2]; Results[3]:=Text[3];
  Text:=Local(0,-Amount);
  Results[4]:=Text[0]; Results[5]:=Text[1];
  Text:='['+Render(Amount,66,67)+']';
  Results[6]:=Text[0]; Results[7]:=Text[1]; Results[8]:=Text[2];
  Results[9]:=Text[3]; Results[10]:=Text[4]; Results[11]:=Text[5];
  Text:='P';
  Text:=Text+Render(Amount,67,68);
  Results[12]:=Text[0]; Results[13]:=Text[1]; Results[14]:=Text[2];
  Results[15]:=Text[3]; Results[16]:=Text[4];
  Text:=Render(-Amount,69,70);
  Results[17]:=Text[0]; Results[18]:=Text[1]; Results[19]:=Calls;
  Results[20]:={MARKER};
  while true do;
end.
"""
UNIT = """unit MixedResults;
var Calls:Byte;
function Render(Value:Extended; A,B:Byte):string[3];
implementation
function Render(Value:Extended; A,B:Byte):string[3];
begin
  Inc(Calls);
  if Value<0.0 then begin Result:='N'; Exit; end;
  Result:='R';
  Result:=Result+Char(A);
  Result:=Result+Char(B);
end;
end.
"""


def write(source, text):
    source.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    return source


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    unit = write(WORK / 'MixedResults.mpas', UNIT)
    native.WORK = WORK / 'native'
    native_target = get_target('STM32H743VI')
    compiler = native.prepare_native(native_target)
    native_out, legacy = native.build_native(
        compiler, native_target, source, [unit], options=('-SSA', '-O11111114'),
        libraries=('__Lib_String.emcl',),
    )
    native_result = native_values(native_out, legacy, native_target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_result == NATIVE_EXPECTED, (native_result, NATIVE_EXPECTED)
    differences = [i for i, (a, b) in enumerate(zip(EXPECTED, native_result)) if a != b]
    print(native_target.name, len(differences), 'mPARM argument-clobber differences', flush=True)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F767ZI'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [unit], out, profile, target=name)
            with patch.object(emulator, 'Uc', vfpv3_model):
                values, _ = emulator.execute_target(out, NAME, len(EXPECTED), MARKER, target)
            assert values == EXPECTED, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'fixed result checks passed', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeValues': native_result, 'nativeDifferences': differences,
        'nativeSha256': legacy['sha256'], 'executionModel': 'Unicorn Cortex-A7 VFPv3',
        'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
