"""Verify the NBNS signed length bound and the offset packet byte writes."""
import json

import apc
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values


ROOT = native.ROOT
WORK = ROOT / 'build/f767-nbns-copy'
MARKER = 0x600D0081
EXPECTED = [32,32,32,32,165,0,166,183,0, 88,32,32,32,165,0,166,183,1,
            115,116,55,32,165,0,166,183,7, 48,49,54,69,70,0,166,183,16]
PROBE = """program NBNSCopyProbe;
type THostName=string[16];
     TEthConfig=record HostName:THostName; GuardWord:word;end;
     PEthConfig=^TEthConfig;
     TSegment=record Buf:array[0..127] of byte;end;
     TEthPkts=record Snd:TSegment;end;
const cOfs_NBNS_Opt=54;
var EthConfig:TEthConfig; EthPkts:TEthPkts; LastNameByte:byte;
    Results:array[0..36] of dword;
procedure CopyNBNSName(var Pkts:TEthPkts; Config:PEthConfig);
var I:integer;
begin
  for I:=0 to 14 do Pkts.Snd.Buf[cOfs_NBNS_Opt+45+I]:=$20;
  Pkts.Snd.Buf[cOfs_NBNS_Opt+60]:=$A5;
  for I:=0 to Length(Config^.HostName)-1 do
    Pkts.Snd.Buf[cOfs_NBNS_Opt+45+I]:=Config^.HostName[I];
  LastNameByte:=Pkts.Snd.Buf[cOfs_NBNS_Opt+60];
  Pkts.Snd.Buf[cOfs_NBNS_Opt+60]:=0;
end;
procedure SaveResults(Offset:word);
var SavedLength:word;
begin
  Results[Offset]:=EthPkts.Snd.Buf[99]; Results[Offset+1]:=EthPkts.Snd.Buf[100];
  Results[Offset+2]:=EthPkts.Snd.Buf[105]; Results[Offset+3]:=EthPkts.Snd.Buf[113];
  Results[Offset+4]:=LastNameByte; Results[Offset+5]:=EthPkts.Snd.Buf[114];
  Results[Offset+6]:=EthPkts.Snd.Buf[98]; Results[Offset+7]:=EthPkts.Snd.Buf[115];
  SavedLength:=Length(EthConfig.HostName); Results[Offset+8]:=SavedLength;
end;
begin
  EthConfig.GuardWord:=$CAFE;
  EthPkts.Snd.Buf[98]:=$A6; EthPkts.Snd.Buf[115]:=$B7;
  EthConfig.HostName:=''; CopyNBNSName(EthPkts,@EthConfig); SaveResults(0);
  EthConfig.HostName:='X'; CopyNBNSName(EthPkts,@EthConfig); SaveResults(9);
  EthConfig.HostName:='stm32f7'; CopyNBNSName(EthPkts,@EthConfig); SaveResults(18);
  EthConfig.HostName:='0123456789ABCDEF'; CopyNBNSName(EthPkts,@EthConfig); SaveResults(27);
  Results[36]:=$600D0081; while true do;
end.
"""


def main():
    source = WORK / 'inputs/NBNSCopyProbe.mpas'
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
                               {'EthConfig':b'0123456789ABCDEF\x00\x00\xfe\xca',
                                'EthPkts':bytes(98)+b'\xa60123456789ABCDE\0\xb7'},
                               watch_symbols=('MIKROSTRINGLASTINDEX',))
        assert values == EXPECTED, (profile, values, EXPECTED)
        assert sum(stats['watchedCalls'].values())==4, (profile,stats['watchedCalls'])
        result['profiles'][profile] = {'values': values, 'execution': stats,
                                       'binSha256': built['sha256']}
    (ROOT / 'reports/f767-nbns-copy-tests.json').write_text(
        json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(target.name, len(EXPECTED), 'values match mPARM and ARM Debug/Release')


if __name__=='__main__':
    main()
