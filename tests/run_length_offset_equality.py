"""Check exact Length comparisons and overflow boundaries for Byte offsets."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/length-offset-equality'
NAME = 'LengthOffsetEqualityProbe'
MARKER = 0x600D00BD
LENGTHS = (0,10,80)
EXPECTED = [int(size==index+10) for size in LENGTHS for index in range(256) for _ in range(2)] + [1,0,0]
NATIVE_EXPECTED = [int(size==((index+10)&255)) for size in LENGTHS for index in range(256) for _ in range(2)] + [1,0,0]
SOURCE = f"""program {NAME};
var TextData:string[80]; Index,Sample:Word;
    Results:array[0..1539] of DWord;

function Direct(Offset:Byte):Byte;
begin
  Result:=0;
  if (Length(TextData)=Offset+10) then Result:=1;
end;

function Reverse(Offset:Byte):Byte;
begin
  Result:=0;
  if (Offset+10=Length(TextData)) then Result:=1;
end;

function Exact(Offset:Byte):Boolean;
begin
  Result:=(Length(TextData)=Offset+10) and (TextData[Offset]='A') and (TextData[Offset+9]=Byte('J'));
end;

begin
  for Sample:=0 to 2 do begin
    case Sample of
      0: TextData:='';
      1: TextData:='ABCDEFGHIJ';
      2: TextData:='{'X'*80}';
    end;
    for Index:=0 to 255 do begin
      Results[512*Sample+2*Index]:=Direct(Byte(Index));
      Results[512*Sample+2*Index+1]:=Reverse(Byte(Index));
    end;
  end;
  TextData:='ABCDEFGHIJ';
  if Exact(0) then Results[1536]:=1;
  if Exact(1) then Results[1537]:=1;
  TextData:='';
  if Exact(246) then Results[1538]:=1;
  Results[1539]:={MARKER};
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
    differences = [i for i, (a, b) in enumerate(zip(EXPECTED,native_result)) if a!=b]
    assert native_result == NATIVE_EXPECTED, differences
    print(native_target.name, len(differences), 'mPARM differs due to Byte promotion', flush=True)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, target)
            assert values == EXPECTED, (name, profile, [i for i,(a,b) in enumerate(zip(values,EXPECTED)) if a!=b])
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'length equality results matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'positiveResults': [i for i, value in enumerate(EXPECTED) if value],
        'nativeSha256': legacy['sha256'], 'nativeDifferences': differences, 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
