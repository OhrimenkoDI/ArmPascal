"""Compare literals against inline Byte arrays in a directly imported record type."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/inline-byte-field-comparisons'
NAME = 'InlineByteFieldProbe'
MARKER = 0x600D00C0
EXPECTED = [0, 1, 1, 1, 0, 1, 0, 0, 1, 1, 1]
SOURCE = """program InlineByteFieldProbe;
uses BytePackets;
var Packet: TPacket;
    Results: array[0..11] of DWord;
    K: Byte;

procedure Check(var Header: TPacket; Offset: Byte);
begin
  if Header.Values[Offset]<>' ' then Results[Offset-2]:=1;
  if Header.Values[Offset]=#255 then Results[Offset+2]:=1;
end;

begin
  Packet.Values[2]:=32;
  Packet.Values[3]:=255;
  Packet.Values[4]:=0;
  Packet.Values[5]:=65;
  for K:=2 to 5 do Check(Packet,K);
  if Packet.Values[2]=' ' then Results[8]:=1;
  if Packet.Values[3]=#255 then Results[9]:=1;
  if Packet.Values[4]=#0 then Results[10]:=1;
  Results[11]:=$600D00C0;
  while true do;
end.
"""
PACKETS = """unit BytePackets;
type TPacket=record
  Values:array[2..5] of Byte;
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
            print(name, profile, len(values), 'inline Byte comparisons matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
