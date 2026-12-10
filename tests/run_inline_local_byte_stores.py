"""Run literal stores into local inline Byte arrays with independent scopes."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/inline-local-byte-stores'
NAME = 'InlineLocalByteProbe'
MARKER = 0x600D00C4
EXPECTED = [73, 68, 80, 75, 255, 68, 71, 80, 75]
SOURCE = """program InlineLocalByteProbe;
const LastByte=6;
var Results: array[0..9] of DWord;

procedure IdentityFrame;
var Packet: array[2..LastByte] of Byte;
begin
  Packet[2]:='I'; Packet[3]:='D'; Packet[4]:='P'; Packet[5]:='K';
  Packet[LastByte]:=#255;
  Results[0]:=Packet[2]; Results[1]:=Packet[3];
  Results[2]:=Packet[4]; Results[3]:=Packet[5];
  Results[4]:=Packet[LastByte];
end;

procedure DiagnosticFrame;
var Packet: array[0..3] of Byte;
begin
  Packet[0]:='D'; Packet[1]:='G'; Packet[2]:='P'; Packet[3]:='K';
  Results[5]:=Packet[0]; Results[6]:=Packet[1];
  Results[7]:=Packet[2]; Results[8]:=Packet[3];
end;

begin
  IdentityFrame;
  DiagnosticFrame;
  Results[9]:=$600D00C4;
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
        compiler, native_target, source, units, options=('-SSA', '-O11111114'),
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
            print(name, profile, len(values), 'inline local Byte stores matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
