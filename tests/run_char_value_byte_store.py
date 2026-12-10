"""Check Char value parameter copies to typed Byte storage across ARM profiles."""
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/char-value-byte-store'
NAME = 'CharValueByteProbe'
MARKER = 0x600D00B9
EXPECTED = [value * 257 for value in range(256)] + [255, 13, 65 * 257 + 66, 2000 + 66 * 2 - 65]
SOURCE = f"""program {NAME};
uses CharValueReceiver;
type TPayload = record Text: string[4]; end;
var Results:array[0..260] of DWord;
    Payload: TPayload;
    Encoded:string[2]; Index:Word; Destination:Byte;
begin
  Encoded:='A';
  for Index:=0 to 255 do begin
    Encoded[0]:=Byte(Index);
    Results[Index]:=Decode(Encoded[0]);
    Results[Index]:=Results[Index] or (DWord(LastByte) shl 8);
  end;
  if Store(#255,Destination) then Results[256]:=Destination;
  if Store(#13,Destination) then Results[257]:=Destination;
  Payload.Text:='AB';
  Results[258]:=Decode(Payload.Text[0])*257+Decode(Payload.Text[1]);
  Results[259]:=2000+Decode(Payload.Text[1])*2-Decode(Payload.Text[0]);
  Results[260]:={MARKER};
  while true do;
end.
"""
UNIT = """unit CharValueReceiver;
var LastByte:Byte;
function Decode(Incoming:Char):Byte;
function Store(Incoming:Char; var Destination:Byte):Boolean;
implementation
function Decode(Incoming:Char):Byte;
var Local:Byte;
begin
  Local:=Incoming;
  LastByte:=Incoming;
  Result:=Local;
end;
function Store(Incoming:Char; var Destination:Byte):Boolean;
begin
  Destination:=Incoming;
  Result:=true;
end;
end.
"""


def write(source, data):
    source.write_bytes(data.replace('\n','\r\n').encode('ascii'))
    return source


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    unit = write(WORK / 'CharValueReceiver.mpas', UNIT)
    native.WORK = WORK / 'native'
    native_target = get_target('STM32H743VI')
    compiler = native.prepare_native(native_target)
    native_out, legacy = native.build_native(
        compiler, native_target, source, [unit], options=('-SSA', '-O11111114'),
    )
    native_result = native_values(native_out, legacy, native_target, compiler, NAME, len(EXPECTED), MARKER)
    assert native_result == EXPECTED, (native_result, EXPECTED)
    print(native_target.name, len(native_result), 'mPARM results matched', flush=True)
    images = []
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            built = apc.build(source, [unit], out, profile, target=name)
            values, _ = execute_target(out, NAME, len(EXPECTED), MARKER, target)
            assert values == native_result, (name, profile, values)
            images.append({'target': name, 'profile': profile, 'sha256': built['sha256']})
            print(name, profile, len(values), 'Char to Byte checks passed', flush=True)
    (WORK / 'results.json').write_text(json.dumps({
        'values': EXPECTED, 'nativeSha256': legacy['sha256'], 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
