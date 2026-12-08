"""Exercise the GOZ-Window Copy procedure from a separate USES unit."""

import json
import re
from unittest.mock import patch

import apc
import compare_targets as native
from compat.targets import get_target
from run_record_layout import observe
from run_record_strings import native_values


WORK = native.ROOT / 'build/legacy-copy'
SNAPSHOT = native.ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-Window/Libs/uLibProc.mpas'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D0072
EXPECTED = [68,69,70,71,72,73,74,75,0,45, 70,0,45, 45,0,45, 67,68,69,0,69]


def fixtures():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True, exist_ok=True)
    entry, owner = inputs / 'CopyProbe.mpas', inputs / 'LegacyCopySource.mpas'
    original = SNAPSHOT.read_text(encoding='cp1251')
    signature, body = re.search(r'(Procedure Copy\([^\n]*?\);)\s+(var\s+.*?\nend;)',
                                original, re.DOTALL).groups()
    unit_source = '\n'.join(['unit LegacyCopySource;', signature, 'implementation', signature, body, 'end.', ''])
    count = len(EXPECTED)
    program_source = f'''program CopyProbe;
uses LegacyCopySource;
var Results:array[0..{count}] of dword;
    SourceText,ReceiverText:string[15];
    I:word;
    StartAt:byte;
begin
  SourceText:='ABCDEFGHIJK';
  ReceiverText:='------------';
  StartAt:=11;
  Copy(SourceText,ReceiverText,StartAt-8,8);
  for I:=0 to 9 do Results[I]:=ReceiverText[I];
  ReceiverText:='------------';
  Copy(SourceText,ReceiverText,5,1);
  for I:=0 to 2 do Results[10+I]:=ReceiverText[I];
  ReceiverText:='------------';
  Copy(SourceText,ReceiverText,5,0);
  for I:=0 to 2 do Results[13+I]:=ReceiverText[I];
  Copy(SourceText,SourceText,2,3);
  for I:=0 to 4 do Results[16+I]:=SourceText[I];
  Results[{count}]:=${MARKER:08X};
  while true do;
end.
'''
    for path, source in [(entry, program_source), (owner, unit_source)]:
        path.write_bytes(source.replace('\n', '\r\n').encode('ascii'))
    return entry, owner


def run_native(entry, owner):
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        out, built = native.build_native(compiler, TARGET, entry, [owner], libraries=['__Lib_String.emcl'])
    values = native_values(out, built, TARGET, compiler, entry.stem, len(EXPECTED), MARKER)
    assert values == EXPECTED, values
    return {'values': values, 'binSha256': built['sha256']}


def main():
    entry, owner = fixtures()
    report = {'target': TARGET.name, 'hardwareTested': False, 'snapshotSha256': native.sizes.sha(SNAPSHOT),
              'expected': EXPECTED, 'profiles': {'mPARM': run_native(entry, owner)}}
    for profile in ('debug', 'release'):
        out = WORK / profile
        built = apc.build(entry, [owner], out, profile, target=TARGET.name)
        values, _ = observe(out, entry.stem, len(EXPECTED), MARKER, TARGET)
        assert values == EXPECTED, (profile, values)
        report['profiles'][profile] = {'values': values, 'binSha256': built['sha256']}
    (native.ROOT / 'reports/legacy-copy-tests.json').write_text(json.dumps(report,indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
