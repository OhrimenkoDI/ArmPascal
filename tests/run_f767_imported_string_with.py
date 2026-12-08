"""Verify that bounded `WITH` preserves imported string operations around it."""
import json

import apc
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values


ROOT = native.ROOT
WORK = ROOT / 'build/f767-imported-string-with'
MARKER = 0x600D0071
EXPECTED = [2, 19, 3, 5, 65, 66, 67, 0, 79, 75]
STORE = """unit StringStore;
var Shared:string[12];
const Banner:string[4]='OK';
implementation
end.
"""
PROBE = """program StringWithProbe;
uses StringStore;
type TState=record Count:word; end;
var Counter,Backup:TState; Results:array[0..10] of dword;
begin
  Shared:='AB';
  Results[0]:=Length(Shared);
  Counter.Count:=3; Backup.Count:=5;
  with Counter do begin
    with Backup do begin Count:=Count+2; end;
    case Count of
      3:begin Count:=Count+16; end;
    end;
    Results[1]:=Count;
  end;
  Shared:=Shared+'C';
  Results[2]:=Length(Shared);
  Results[3]:=SizeOf(Banner);
  Results[4]:=Byte(Shared[0]); Results[5]:=Byte(Shared[1]);
  Results[6]:=Byte(Shared[2]); Results[7]:=Byte(Shared[3]);
  Results[8]:=Byte(Banner[0]); Results[9]:=Byte(Banner[1]);
  Results[10]:=$600D0071;
  while true do;
end.
"""


def main():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True, exist_ok=True)
    source, unit = inputs / 'StringWithProbe.mpas', inputs / 'StringStore.mpas'
    for path, text in ((source, PROBE), (unit, STORE)):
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
    (ROOT / 'reports/f767-imported-string-with-tests.json').write_text(
        json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(target.name, len(EXPECTED), 'values match mPARM and ARM Debug/Release')


if __name__ == '__main__':
    main()
