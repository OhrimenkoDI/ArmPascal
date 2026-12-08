"""Verify an imported nested DWord field named Length alongside the intrinsic."""
import json

import apc
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values


ROOT = native.ROOT
WORK = ROOT / 'build/f767-nested-length'
MARKER = 0x600D007B
EXPECTED = [60, 0x12345678, 0x76543210, 0xCAFE, 7, 2, 4]
OWNER = """unit FrameTypes;
type TFrameInfo=record FirstDesc,LastDesc,SegmentCount,Length,BufferAddress:dword; end;
     TFrameHandle=record Reserved:array[0..11] of dword; RxFrameInfos:TFrameInfo; end;
procedure AssignLength(var Handle:TFrameHandle; Value:dword);
implementation
procedure AssignLength(var Handle:TFrameHandle; Value:dword);
begin Handle.RxFrameInfos.Length:=Value; end;
end.
"""
PROBE = """program NestedLengthProbe;
uses FrameTypes;
type TOther=record CountWord:word; end;
var Handle:TFrameHandle; OtherRecord:TOther; WorkText:string[4];
    Results:array[0..7] of dword;
begin
  Handle.RxFrameInfos.BufferAddress:=$CAFE;
  AssignLength(Handle,$12345678);
  with OtherRecord do begin CountWord:=7; end;
  Results[0]:=DWord(@Handle.RxFrameInfos.Length)-DWord(@Handle);
  Results[1]:=Handle.RxFrameInfos.Length;
  Handle.RxFrameInfos.Length:=$76543210;
  Results[2]:=Handle.RxFrameInfos.Length;
  Results[3]:=Handle.RxFrameInfos.BufferAddress; Results[4]:=OtherRecord.CountWord;
  WorkText:='AB'; Results[5]:=Length(WorkText);
  Results[6]:=SizeOf(Handle.RxFrameInfos.Length); Results[7]:=$600D007B;
  while true do;
end.
"""


def main():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True, exist_ok=True)
    source, unit = inputs / 'NestedLengthProbe.mpas', inputs / 'FrameTypes.mpas'
    for path, text in ((source, PROBE), (unit, OWNER)):
        path.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    target = TARGETS['STM32F767ZI']
    native.WORK = WORK / 'native'
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, [unit], libraries=['__Lib_String.emcl'])
    values = native_values(out, built, target, compiler, source.stem, len(EXPECTED), MARKER)
    assert values == EXPECTED, ('mPARM', values, EXPECTED)
    result = {'target': target.name, 'hardwareTested': False,
              'mPARM': {'values': values, 'binSha256': built['sha256']}, 'profiles': {}}
    for profile in ('debug', 'release'):
        out = WORK / profile
        built = apc.build(source, [unit], out, profile, target=target.name)
        values, stats = observe(out, source.stem, len(EXPECTED), MARKER, target)
        assert values == EXPECTED, (profile, values, EXPECTED)
        result['profiles'][profile] = {'values': values, 'execution': stats,
                                       'binSha256': built['sha256']}
    (ROOT / 'reports/f767-nested-length-tests.json').write_text(
        json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(target.name, len(EXPECTED), 'values match mPARM and ARM Debug/Release')


if __name__=='__main__':
    main()
