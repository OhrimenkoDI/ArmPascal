"""Verify the mPARM String[N] byte-list ABI and readonly HostName copy."""
import json

import apc
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values


ROOT = native.ROOT
WORK = ROOT / 'build/f767-string-aggregates'
MARKER = 0x600D0077
EXPECTED = [17, 7, *b'stm32f7', 0, 0, 1, 65, 0, 66, 255, 66, 0, 5, 4, 0, 7, 115, 55, 0]
PROBE = """program StringAggregateProbe;
type THostName=string[16];
     TInfo=record HostName:THostName; ControlWord:word; end;
const DeviceHost:THostName=('s','t','m','3','2','f','7',0);
      Embedded:THostName=('A',#0,'B',0xFF,$42);
      FullText:string[4]=('X','Y','Z','W');
var Config:TInfo; Results:array[0..25] of dword; I:word;
begin
  Results[0]:=SizeOf(DeviceHost); Results[1]:=Length(DeviceHost);
  for I:=0 to 7 do Results[2+I]:=Byte(DeviceHost[I]);
  Results[10]:=Byte(DeviceHost[16]);
  Results[11]:=Length(Embedded);
  for I:=0 to 5 do Results[12+I]:=Byte(Embedded[I]);
  Results[18]:=SizeOf(FullText); Results[19]:=Length(FullText);
  Results[20]:=Byte(FullText[4]);
  Config.HostName:=DeviceHost;
  Results[21]:=Length(Config.HostName); Results[22]:=Byte(Config.HostName[0]);
  Results[23]:=Byte(Config.HostName[6]); Results[24]:=Byte(Config.HostName[7]);
  Results[25]:=$600D0077;
  while true do;
end.
"""


def main():
    source = WORK / 'inputs/StringAggregateProbe.mpas'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(PROBE.replace('\n', '\r\n').encode('ascii'))
    target = TARGETS['STM32F767ZI']
    native.WORK = WORK / 'native'
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, (), libraries=['__Lib_String.emcl'])
    values = native_values(out, built, target, compiler, source.stem, len(EXPECTED), MARKER)
    assert values == EXPECTED, ('mPARM', values, EXPECTED)
    result = {'target': target.name, 'hardwareTested': False,
              'mPARM': {'values': values, 'binSha256': built['sha256']}, 'profiles': {}}
    for profile in ('debug', 'release'):
        out = WORK / profile
        built = apc.build(source, [], out, profile, target=target.name)
        values, stats = observe(out, source.stem, len(EXPECTED), MARKER, target,
                               {'Config':b'stm32f7'+bytes(10)})
        assert values == EXPECTED, (profile, values, EXPECTED)
        raw = bytes.fromhex(stats['rawRecordBytes']['Config'])
        assert raw in (out / (source.stem+'.bin')).read_bytes(), 'Aggregate absent from Flash image'
        result['profiles'][profile] = {'values': values, 'execution': stats,
                                       'binSha256': built['sha256']}
    (ROOT / 'reports/f767-string-aggregates-tests.json').write_text(
        json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(target.name, len(EXPECTED), 'values match mPARM and ARM Debug/Release')


if __name__ == '__main__':
    main()
