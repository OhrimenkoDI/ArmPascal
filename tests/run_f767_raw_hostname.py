"""Verify the independently typed 32-byte and String fields named HostName."""
import json

import apc
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values


ROOT = native.ROOT
WORK = ROOT / 'build/f767-raw-hostname'
MARKER = 0x600D0083
RAW = [3*i if i not in (7,31) else 0 if i==7 else 255 for i in range(32)]
EXPECTED = [32,32,*RAW,7,17,0xCAFE]
PROBE = """program RawHostNameProbe;
type TConfig=record HostName:string[16];end;
     THostName_NBNS=array[32] of byte;
     TNBNS_Options=record HostName:THostName_NBNS; Guard:word;end;
     PNBNS_Options=^TNBNS_Options;
     TPacket=record Options:TNBNS_Options;end;
var Config:TConfig; Pkt:TPacket;
    Results:array[0..37] of dword; I,InSize:word;
procedure CaptureRawName(Opts:PNBNS_Options);
var I:word; RawPtr:^byte;
begin
  InSize:=SizeOf(Opts^.HostName);
  RawPtr:=@Opts^.HostName;
  for I:=0 to 31 do begin
    RawPtr^:=Byte(3*I); Inc(RawPtr);
  end;
  Opts^.HostName[7]:=0; Opts^.HostName[31]:=255;
end;
begin
  Config.HostName:='stm32f7';
  Pkt.Options.Guard:=$CAFE;
  CaptureRawName(@Pkt.Options);
  Results[0]:=InSize; Results[1]:=SizeOf(Pkt.Options.HostName);
  for I:=0 to 31 do Results[2+I]:=Pkt.Options.HostName[I];
  Results[34]:=Length(Config.HostName); Results[35]:=SizeOf(Config.HostName);
  Results[36]:=Pkt.Options.Guard; Results[37]:=$600D0083;
  while true do;
end.
"""


def main():
    source = WORK / 'inputs/RawHostNameProbe.mpas'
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
                               {'Pkt':bytes(RAW)+b'\xfe\xca',
                                'Config':b'stm32f7'+bytes(10)})
        assert values == EXPECTED, (profile, values, EXPECTED)
        result['profiles'][profile] = {'values': values, 'execution': stats,
                                       'binSha256': built['sha256']}
    (ROOT / 'reports/f767-raw-hostname-tests.json').write_text(
        json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(target.name, len(EXPECTED), 'values match mPARM and ARM Debug/Release')


if __name__=='__main__':
    main()
