"""Compare byte-array stores for module, local and VAR storage."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/named-byte-array-stores'
NAME = 'NamedByteArrayStoreProbe'
MARKER = 0x600D00BE
EXPECTED = [67, 255, 0, 170, 221, 88, 52, 0, 65, 53]
SOURCE = f"""program {NAME};
const FrameSize=8;
type TPayload=array[3..FrameSize+2] of Byte;
var Packet:TPayload;
    Results:array[0..10] of DWord;

procedure WriteByRef(var Value:TPayload; Index:Word);
begin
  Value[Index]:='A';
  Value[Index+1]:='0'+Byte(5);
end;

procedure Prepare;
var Local:TPayload; Offset:Word;
begin
  Local[3]:='X';
  Offset:=1; Local[3+Offset]:='0'+Byte(4);
  Local[5]:=#0;
  Results[5]:=Local[3]; Results[6]:=Local[4]; Results[7]:=Local[5];
  WriteByRef(Local,8);
  Results[8]:=Local[8]; Results[9]:=Local[9];
end;

begin
  Packet[3]:='C'; Packet[4]:=#255; Packet[5]:=#0;
  Packet[6]:=170; Packet[10]:=221;
  Results[0]:=Packet[3]; Results[1]:=Packet[4]; Results[2]:=Packet[5];
  Results[3]:=Packet[6]; Results[4]:=Packet[10];
  Prepare;
  Results[10]:={MARKER};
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
            assert values == native_result, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'named array stores matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
