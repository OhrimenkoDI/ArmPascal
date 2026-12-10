"""Measure only the legacy type widths on the installed mPARM H743 target."""

import json

import apc
import compare_targets as legacy
from compat.targets import get_target
from run_record_strings import native_values


WORK=apc.ROOT/'build/h743-double-oracle'
MARKER=0x600D0091
SOURCE='''program H7DoubleAlias;
var Results: array[0..3] of DWord;
    LargeDouble: Double;
    LargeExtended: Extended;
    SingleValue: Real;
begin
  Results[0]:=SizeOf(LargeDouble);
  Results[1]:=SizeOf(LargeExtended);
  Results[2]:=SizeOf(SingleValue);
  Results[3]:=$600D0091;
  while true do;
end.
'''


def main():
    target=get_target('STM32H743VI')
    legacy.WORK=WORK
    source=WORK/'inputs/H7DoubleAlias.mpas'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    compiler=legacy.prepare_native(target)
    out,built=legacy.build_native(compiler,target,source,[],options=('-SSA','-O11111114'))
    values=native_values(out,built,target,compiler,source.stem,3,MARKER)
    assert values==[4,8,4],values
    report={'values':values,'binSha256':built['sha256']}
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report,flush=True)


if __name__=='__main__':
    main()
