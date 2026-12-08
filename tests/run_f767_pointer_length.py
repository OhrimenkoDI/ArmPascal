"""Verify numeric Length lvalues carried through a named Pascal pointer."""
import json

import apc
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values


ROOT = native.ROOT
WORK = ROOT / 'build/f767-pointer-length'
MARKER = 0x600D007D
EXPECTED = [2, 0xFE81, 0xCAFE, 0xFE, 0x81, 0xA5, 0x76543210, 4]
PROBE = """program PointerLengthProbe;
type TIPv4_Header=record VerLen,Service:byte; Length,GuardWord:word; end;
     PIPv4_Header=^TIPv4_Header;
     TFrameInfo=record SegmentCount,Length: dword; end;
     TFrameHandle=record PrefixValue:word; RxFrameInfos:TFrameInfo; end;
     PFrameHandle=^TFrameHandle;
var Header:TIPv4_Header; Handle:TFrameHandle; WireBuf:array[0..2] of byte;
    Results:array[0..8] of dword;
procedure GetWord_(Src:^byte;var FieldValue:word);
begin
  FieldValue:=Word(Src^) shl 8;
  Inc(Src);
  FieldValue:=FieldValue or Word(Src^);
end;
procedure SetWord_(Dst:^byte;FieldValue:word);
begin
  Dst^:=Byte(FieldValue shr 8); Inc(Dst); Dst^:=Byte(FieldValue);
end;
procedure ReadHeader(Src:^byte; IP:PIPv4_Header);
begin GetWord_(Src, IP^.Length); end;
procedure WriteHeader(Dst:^byte; IP:PIPv4_Header);
begin SetWord_(Dst, IP^.Length); end;
procedure QueueLength(Receiver:PFrameHandle);
begin Receiver^.RxFrameInfos.Length:=$76543210; end;
begin
  Header.GuardWord:=$CAFE;
  WireBuf[0]:=$FE; WireBuf[1]:=$81; WireBuf[2]:=$A5;
  ReadHeader(@WireBuf[0],@Header);
  Results[0]:=DWord(@Header.Length)-DWord(@Header); Results[1]:=Header.Length;
  Results[2]:=Header.GuardWord;
  WireBuf[0]:=0; WireBuf[1]:=0;
  WriteHeader(@WireBuf[0],@Header);
  Results[3]:=WireBuf[0]; Results[4]:=WireBuf[1]; Results[5]:=WireBuf[2];
  QueueLength(@Handle);
  Results[6]:=Handle.RxFrameInfos.Length;
  Results[7]:=SizeOf(Handle.RxFrameInfos.Length); Results[8]:=$600D007D;
  while true do;
end.
"""


def main():
    source = WORK / 'inputs/PointerLengthProbe.mpas'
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
                               {'Header':b'\x00\x00\x81\xfe\xfe\xca',
                                'WireBuf':b'\xfe\x81\xa5'})
        assert values == EXPECTED, (profile, values, EXPECTED)
        result['profiles'][profile] = {'values': values, 'execution': stats,
                                       'binSha256': built['sha256']}
    (ROOT / 'reports/f767-pointer-length-tests.json').write_text(
        json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(target.name, len(EXPECTED), 'values match mPARM and ARM Debug/Release')


if __name__=='__main__':
    main()
