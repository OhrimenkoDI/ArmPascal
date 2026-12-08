"""Exercise the GOZ-Window sbit/formal name overlap on F767 ARM binaries."""

import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
import compare_targets as native
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/sbit-public-scope'
TARGET = get_target('STM32F767ZI')
MARKER = 0x600D0073
EXPECTED = [0xC0,0xF1,0x40000080,0x25]


def fixtures():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    sources = {
        'StatusPort.mpas': '''unit StatusPort;
var MainStatus:DWord; absolute $2000F000;
    NeedTestCRC32:sbit at MainStatus.7;
implementation
end.
''',
        'CRCProbe.mpas': '''unit CRCProbe;
function Check(NeedTestCRC32:boolean):DWord;
implementation
function Check(NeedTestCRC32:boolean):DWord;
begin
  if NeedTestCRC32 then result:=$F1 else result:=$C0;
end;
end.
''',
        'ScopeProbe.mpas': f'''program ScopeProbe;
uses StatusPort, CRCProbe;
var Results:array[0..{len(EXPECTED)}] of DWord;
begin
  MainStatus:=$25;
  if NeedTestCRC32=1 then Results[0]:=Check(true) else Results[0]:=Check(false);
  MainStatus:=$40000080;
  if NeedTestCRC32=1 then Results[1]:=Check(true) else Results[1]:=Check(false);
  Results[2]:=MainStatus;
  MainStatus:=$25;
  Results[3]:=MainStatus;
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
''',
    }
    for name, body in sources.items():
        (inputs / name).write_bytes(body.replace('\n','\r\n').encode('ascii'))
    return inputs / 'ScopeProbe.mpas', [inputs / name for name in ('StatusPort.mpas','CRCProbe.mpas')]


def run_native(entry, units):
    with patch.object(native,'WORK',WORK/'native'):
        compiler = native.prepare_native(TARGET)
        out, built = native.build_native(compiler,TARGET,entry,units)
    values = native_values(out,built,TARGET,compiler,entry.stem,len(EXPECTED),MARKER)
    assert values == EXPECTED, values
    return {'values': values,'binSha256': built['sha256']}


def main():
    entry, units = fixtures()
    report = {'target': TARGET.name, 'hardwareTested': False,'profiles': {'mPARM': run_native(entry,units)}}
    for profile in ('debug','release'):
        out = WORK / profile
        built = apc.build(entry,units,out,profile,target=TARGET.name)
        values, stats = execute_target(out,entry.stem,len(EXPECTED),MARKER,TARGET,inspect_dtcm=True)
        assert values == EXPECTED,(profile,values)
        report['profiles'][profile] = {'values': values,'binSha256': built['sha256'],'dtcmWrites': stats['dtcmWrites']}
    (apc.ROOT/'reports/sbit-public-scope-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
