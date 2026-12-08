"""Verify fixed-width HostName byte traversal, including bytes after NUL."""
import json

import apc
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values


ROOT = native.ROOT
WORK = ROOT / 'build/f767-fixed-string-pointers'
MARKER = 0x600D0079
UPPER = [65, 0, 90, 255, 96, 123, *([0]*10), 89]
EXPECTED = [*UPPER, *UPPER, 97, 0xABCD, 0xCAFE, 17]
PROBE = """program StringPointerProbe;
type THostName=string[16];
     PHostName=^THostName;
     TTarget=record BeforeWord:word; HostName:THostName; AfterWord:word; end;
var SourceText:THostName; TargetBlock:TTarget;
    Results:array[0..38] of dword; Index:word;
procedure MakeUpper(Src,Tgt:PHostName);
var I:integer; C:byte;
begin
  for I:=0 to SizeOf(THostName)-1 do begin
    C:=Src^[I];
    if ($61<=C) and (C<=$7A) then C:=C-$20;
    Tgt^[I]:=C;
  end;
end;
begin
  TargetBlock.BeforeWord:=$ABCD; TargetBlock.AfterWord:=$CAFE;
  SourceText[0]:=97; SourceText[1]:=0; SourceText[2]:=122;
  SourceText[3]:=255; SourceText[4]:=96; SourceText[5]:=123;
  SourceText[16]:=121;
  MakeUpper(@SourceText,@TargetBlock.HostName);
  Results[34]:=Byte(SourceText[0]);
  MakeUpper(@SourceText,@SourceText);
  for Index:=0 to 16 do begin
    Results[Index]:=Byte(TargetBlock.HostName[Index]);
    Results[17+Index]:=Byte(SourceText[Index]);
  end;
  Results[35]:=TargetBlock.BeforeWord; Results[36]:=TargetBlock.AfterWord;
  Results[37]:=SizeOf(THostName); Results[38]:=$600D0079;
  while true do;
end.
"""


def main():
    source = WORK / 'inputs/StringPointerProbe.mpas'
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
                               {'SourceText':bytes(UPPER),
                                'TargetBlock':b'\xcd\xab'+bytes(UPPER)+b'\x00\xfe\xca'})
        assert values == EXPECTED, (profile, values, EXPECTED)
        result['profiles'][profile] = {'values': values, 'execution': stats,
                                       'binSha256': built['sha256']}
    (ROOT / 'reports/f767-fixed-string-pointers-tests.json').write_text(
        json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(target.name, len(EXPECTED), 'values match mPARM and ARM Debug/Release')


if __name__=='__main__':
    main()
