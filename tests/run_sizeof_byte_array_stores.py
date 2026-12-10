"""Run byte-array stores whose upper bound uses the backend SizeOf."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/sizeof-byte-array-stores'
NAME = 'SizeOfArrayProbe'
MARKER = 0x600D00C1
EXPECTED = [77, 86, 80, 75, 8, 24, 221]
SOURCE = """program SizeOfArrayProbe;
uses BytePackets;
const Header=12; Trailer=4;
var Frame:array[0..SizeOf(TPacket)+Header+Trailer-1] of Byte;
    Results:array[0..7] of DWord;

begin
  Frame[0]:='M'; Frame[1]:='V'; Frame[2]:='P'; Frame[3]:='K';
  Frame[SizeOf(Frame)-1]:=221;
  Results[0]:=Frame[0]; Results[1]:=Frame[1];
  Results[2]:=Frame[2]; Results[3]:=Frame[3];
  Results[4]:=SizeOf(TPacket); Results[5]:=SizeOf(Frame);
  Results[6]:=Frame[SizeOf(Frame)-1];
  Results[7]:=$600D00C1;
  while true do;
end.
"""
PACKETS = """unit BytePackets;
type TPacket=record
  Flags, MessageId: DWord;
end;
implementation
end.
"""


def write(source, data):
    source.write_bytes(data.replace('\n','\r\n').encode('ascii'))
    return source


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    units = [write(WORK / 'BytePackets.mpas', PACKETS)]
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
            print(name, profile, len(values), 'SizeOf array stores matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
