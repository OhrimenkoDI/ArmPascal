"""Check Byte plus ASCII stores into a string field and its neighboring bytes."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/string-byte-ordinal-sum'
NAME = 'StringByteOrdinalProbe'
MARKER = 0x600D00BC
EXPECTED = [(48 + index) & 255 for index in range(256)] + [65, 90, 0, 170, 53]
SOURCE = f"""program {NAME};
type TEnvelope=record
  Reserved:Byte;
  Text:string[6];
end;
var Packet:TEnvelope; Plain:string[4];
    Digit:Byte; Index:Word;
    Results:array[0..261] of DWord;

procedure WriteDigit(Offset:Byte);
begin
  Packet.Text[1]:='0'+Offset;
end;

begin
  Packet.Reserved:=170;
  Packet.Text:='ABZ';
  for Index:=0 to 255 do begin
    Digit:=Byte(Index);
    if Index<128 then Packet.Text[1]:='0'+Digit else WriteDigit(Digit);
    Results[Index]:=Packet.Text[1];
  end;
  Results[256]:=Packet.Text[0];
  Results[257]:=Packet.Text[2];
  Results[258]:=Packet.Text[3];
  Results[259]:=Packet.Reserved;
  Digit:=5;
  Plain[0]:=#48+Digit;
  Results[260]:=Plain[0];
  Results[261]:={MARKER};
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
    assert native_result == EXPECTED, (native_result[254:], EXPECTED[254:])
    print(native_target.name, len(native_result), 'mPARM results matched', flush=True)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, target)
            assert values == native_result, (name, profile, values[254:])
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'string element stores matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
