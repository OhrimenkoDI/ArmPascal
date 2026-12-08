"""Verify fixed string reads and byte copying through a named record pointer."""
import json

import apc
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values


ROOT = native.ROOT
WORK = ROOT / 'build/f767-pointer-string-field'
MARKER = 0x600D007F
EXPECTED = [0,0,165,165,165,2, 1,1,88,165,165,2, 7,7,115,165,165,2,
            16,16,48,70,165,2, 0xCAFE]
PROBE = """program PointerStringFieldProbe;
type THostName=string[16];
     TEthConfig=record BeforeWord:word; HostName:THostName; GuardWord:word;end;
     PEthConfig=^TEthConfig;
var StateBlock:TEthConfig; Buf:array[0..16] of byte; Results:array[0..25] of dword;
    ScanPtr:^byte; CurrentLength,CopyCount,Distance:word;
procedure Inspect(Config:PEthConfig);
var I:integer;
begin
  CurrentLength:=Length(Config^.HostName);
  ScanPtr:=@Config^.HostName;
  Distance:=DWord(ScanPtr)-DWord(Config);
  Buf[0]:=$A5; Buf[15]:=$A5; Buf[16]:=$A5; CopyCount:=0;
  for I:=0 to Length(Config^.HostName)-1 do begin
    Buf[I]:=Config^.HostName[I];
    Inc(CopyCount);
  end;
end;
procedure SaveResults(Offset:word);
begin
  Results[Offset]:=CurrentLength; Results[Offset+1]:=CopyCount;
  Results[Offset+2]:=Buf[0]; Results[Offset+3]:=Buf[15];
  Results[Offset+4]:=Buf[16]; Results[Offset+5]:=Distance;
end;
begin
  StateBlock.GuardWord:=$CAFE;
  StateBlock.HostName:=''; Inspect(@StateBlock); SaveResults(0);
  StateBlock.HostName:='X'; Inspect(@StateBlock); SaveResults(6);
  StateBlock.HostName:='stm32f7'; Inspect(@StateBlock); SaveResults(12);
  StateBlock.HostName:='0123456789ABCDEF'; Inspect(@StateBlock); SaveResults(18);
  Results[24]:=StateBlock.GuardWord; Results[25]:=$600D007F;
  while true do;
end.
"""


def main():
    source = WORK / 'inputs/PointerStringFieldProbe.mpas'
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
                               {'Buf':b'0123456789ABCDEF\xa5',
                                'StateBlock':b'\x00\x000123456789ABCDEF\x00\x00\xfe\xca'})
        assert values == EXPECTED, (profile, values, EXPECTED)
        result['profiles'][profile] = {'values': values, 'execution': stats,
                                       'binSha256': built['sha256']}
    (ROOT / 'reports/f767-pointer-string-field-tests.json').write_text(
        json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(target.name, len(EXPECTED), 'values match mPARM and ARM Debug/Release')


if __name__=='__main__':
    main()
