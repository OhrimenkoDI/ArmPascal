"""Compare a terminated VAR string literal scan with the native compiler."""

import argparse
import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
import compare_targets as native
from compat.targets import get_target
from run_record_strings import native_values


WORK = native.ROOT / 'build/single-var-string-literal'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D0099
INPUTS = ('', 'Z', 'Test.42', 'Aa0' * 85)
EXPECTED = [value for part in INPUTS for value in [*part.encode('ascii'), 13]]


def fixture():
    calls = '\n'.join(f"  EmitProbeText('{part}');" for part in INPUTS)
    source = f'''program ScanVarLiteral;
var Results:array[0..{len(EXPECTED)}] of DWord;
    Count:word;
function TakeChar(Value:char):byte;
begin
  Results[Count]:=Byte(Value);
  Inc(Count);
  Result:=0;
end;
procedure EmitProbeText(var Text:string);
var I,Unused:integer;
begin
  I:=0;
  while Text[I]>0 do begin
    TakeChar(Text[I]);
    Inc(I);
  end;
  TakeChar(#13);
end;
begin
  Count:=0;
{calls}
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
'''
    folder = WORK / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'ScanVarLiteral.mpas'
    data = source.replace('\n', '\r\n').encode('ascii')
    if path.exists():
        assert path.read_bytes() == data, path
    else:
        path.write_bytes(data)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    entry = fixture()
    report = {'target': TARGET.name, 'inputLengths': [len(part) for part in INPUTS],
              'sourceSha256': native.sizes.sha(entry), 'hardwareTested': False, 'profiles': {}}
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, built = native.build_native(compiler, TARGET, entry, [])
        values = native_values(out, built, TARGET, compiler, entry.stem, len(EXPECTED), MARKER)
        assert values == EXPECTED, values
        report['mPARM'] = {'values': values, 'binSha256': built['sha256']}
    if not args.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            built = apc.build(entry, [], out, profile, target=TARGET.name)
            values, _ = execute_target(out, entry.stem, len(EXPECTED), MARKER, TARGET)
            assert values == EXPECTED, (profile, values)
            report['profiles'][profile] = {'values': values, 'binSha256': built['sha256']}
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
