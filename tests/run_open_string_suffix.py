"""Run open string prefix concatenation with bounded and aliased inputs."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/open-string-suffix'
NAME = 'OpenStringSuffixProbe'
MARKER = 0x600D00C7
EXPECTED = [5, 46, 0, 20, 65, 46, 0, 8, 77, 46, 0]
SOURCE = """program OpenStringSuffixProbe;
var TextOut:string[32];
    SmallPrefix:string[4];
    LargePrefix:string[24];
    TextLength:Word;
    Results:array[0..11] of DWord;

procedure FormatKey(var Prefix:string);
begin TextOut:=Prefix+'.Kp'+#13+#10; end;

begin
  SmallPrefix:='';
  FormatKey(SmallPrefix);
  TextLength:=Length(TextOut);
  Results[0]:=TextLength; Results[1]:=TextOut[0]; Results[2]:=TextOut[5];
  LargePrefix:='Active.Roll.PID';
  FormatKey(LargePrefix);
  TextLength:=Length(TextOut);
  Results[3]:=TextLength; Results[4]:=TextOut[0]; Results[5]:=TextOut[15];
  Results[6]:=TextOut[20];
  TextOut:='RAM';
  FormatKey(TextOut);
  TextLength:=Length(TextOut);
  Results[7]:=TextLength; Results[8]:=TextOut[2]; Results[9]:=TextOut[3];
  Results[10]:=TextOut[8];
  Results[11]:=$600D00C7;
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
    try:
        native_values(native_out, legacy, native_target, compiler, NAME, len(EXPECTED), MARKER)
    except RuntimeError as exc:
        native_failure = str(exc)
    else:
        raise AssertionError('Expected the verified mPARM stack overwrite')
    assert 'UC_ERR_WRITE_UNMAPPED' in native_failure and '___CS2S' in native_failure, native_failure
    assert 'partialResults=[5, 46, 0,' in native_failure, native_failure
    print(native_target.name, 'mPARM overwrites its open concatenation frame', flush=True)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, units, out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, target)
            assert values == EXPECTED, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'open string suffixes matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'nativeFailure': native_failure,
        'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
