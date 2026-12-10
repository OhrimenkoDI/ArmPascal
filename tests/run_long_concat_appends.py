"""Run a long append from multiple fixed sources, including aliasing."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/long-concat-appends'
NAME = 'LongConcatAppendProbe'
MARKER = 0x600D00C6
EXPECTED = [336, 97, 98, 65, 82, 61, 45, 13, 10, 0, 348, 10, 65, 81, 81, 10, 0]
SOURCE = """program LongConcatAppendProbe;
var OutputText:string[400];
    PartKey, Digits:string[8];
    WordLength:Word;
    Results:array[0..17] of DWord;

procedure AppendPair(var Dest:string[400]; var Key, Value:string[8]);
begin Dest:=Dest+'AS5600 '+Key+'='+Value+#13+#10; end;

begin
  OutputText:='aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
  OutputText:=OutputText+'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb';
  PartKey:='Raw'; Digits:='-12';
  AppendPair(OutputText,PartKey,Digits);
  WordLength:=Length(OutputText);
  Results[0]:=WordLength;
  Results[1]:=OutputText[239]; Results[2]:=OutputText[319];
  Results[3]:=OutputText[320]; Results[4]:=OutputText[327];
  Results[5]:=OutputText[330]; Results[6]:=OutputText[331];
  Results[7]:=OutputText[334]; Results[8]:=OutputText[335];
  Results[9]:=OutputText[336];
  PartKey:='Q';
  AppendPair(OutputText,PartKey,PartKey);
  WordLength:=Length(OutputText);
  Results[10]:=WordLength;
  Results[11]:=OutputText[335]; Results[12]:=OutputText[336];
  Results[13]:=OutputText[343]; Results[14]:=OutputText[345];
  Results[15]:=OutputText[347]; Results[16]:=OutputText[348];
  Results[17]:=$600D00C6;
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
            print(name, profile, len(values), 'long multi-source appends matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
