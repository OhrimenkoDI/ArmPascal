"""Check Char appends from a fixed named Byte array with computed indices."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/indexed-char-append'
NAME = 'IndexedCharAppendProbe'
MARKER = 0x600D00B4
EXPECTED = [1, 65, 0, 3, 66, 255, 0, 0, 88, 46, 65, 33, 0]
SOURCE = f"""program {NAME};
type TData=array[1..300] of Byte;
var Payload:TData; Text:string[7]; Index:Word;
    Results:array[0..13] of DWord;

procedure AppendPayload(var Value:string[7]; var Source:TData; Offset:Word);
begin
  Value:=Value+Char(Source[17+Offset]);
end;

begin
  Payload[17]:=65; Payload[18]:=66; Payload[256]:=255; Payload[28]:=0;
  Text:='';
  Index:=0; Text:=Text+Char(Payload[17+Index]);
  Results[0]:=Length(Text); Results[1]:=Text[0]; Results[2]:=Text[1];
  AppendPayload(Text,Payload,1);
  Index:=239; Text:=Text+Char(Payload[17+Index]);
  Results[3]:=Length(Text); Results[4]:=Text[1]; Results[5]:=Text[2]; Results[6]:=Text[3];
  Text:='a'; Text[2]:=88;
  AppendPayload(Text,Payload,11);
  Results[7]:=Text[1]; Results[8]:=Text[2];
  Index:=0; Text:='.'+Char(Payload[17+Index])+'!';
  Results[9]:=Text[0]; Results[10]:=Text[1]; Results[11]:=Text[2]; Results[12]:=Text[3];
  Results[13]:={MARKER};
  while true do;
end.
"""
BOUNDS = """program IndexedCharAppendBounds;
type TData=array[1..5] of Byte;
var Payload:TData; Text:string[1]; Index:Word; Results:array[0..1] of DWord;
begin
  Payload[3]:=65; Index:=1; Text:='b';
  Results[0]:=123;
  Text:=Text+Char(Payload[2+Index]);
  Results[0]:=Text[0]; Results[1]:=$600D00B5;
  while true do;
end.
"""


def write(source, text):
    source.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    return source


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    boundary = write(WORK / 'IndexedCharAppendBounds.mpas', BOUNDS)
    native.WORK = WORK / 'native'
    native_target = get_target('STM32H743VI')
    compiler = native.prepare_native(native_target)
    native_out, legacy = native.build_native(
        compiler, native_target, source, [], options=('-SSA', '-O11111114'),
        libraries=('__Lib_String.emcl',),
    )
    native_result = native_values(native_out, legacy, native_target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_result == EXPECTED, (native_result, EXPECTED)
    print(native_target.name, len(native_result), 'mPARM results matched', flush=True)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, target)
            assert values == EXPECTED, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'indexed append results matched', flush=True)
    out = WORK / 'bounds'
    apc.build(boundary, [], out, 'release', target=native_target.name)
    sentinel, _ = execute_target(out, boundary.stem, 1, 0x600D00B5, native_target, halt=True)
    assert sentinel == [123], sentinel
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeValues': native_result, 'nativeSha256': legacy['sha256'],
        'images': images, 'fullDestination': {'halted': True, 'resultUnchanged': sentinel == [123]},
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
