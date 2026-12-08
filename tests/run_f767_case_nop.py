"""Verify executed NOP instructions in a numeric CASE and normal statements."""
import argparse
import hashlib
import json
from pathlib import Path

import apc
import compare_targets as native
import run_record_layout as layout
import run_record_strings as strings
from compat.targets import TARGETS
from run_goz_window_move_audit import FLASH_BASE,IMAGE_SHA256
from run_nop import traced


ROOT=native.ROOT
WORK=ROOT/'build/f767-case-nop'
MARKER=0x600D0087
EXPECTED=[2,17,0x12345678]
PROBE="""program CaseNopProbe;
type TState=record StateValue:word; end;
var StateBlock:TState; Results:array[0..3] of dword;
    Armed,DefaultCount,GuardWord:dword;
procedure SelectBranch(BranchValue:word);
begin
  case BranchValue of
    $FFFF:nop
    else Inc(DefaultCount);
  end;
end;
begin
  with StateBlock do begin StateValue:=17; end;
  GuardWord:=$12345678;
  Armed:=$A14E009C;
  nop;
  SelectBranch($FFFF); SelectBranch(0); SelectBranch($FFFF); SelectBranch(8);
  Results[0]:=DefaultCount; Results[1]:=StateBlock.StateValue; Results[2]:=GuardWord;
  Results[3]:=$600D0087;
  while true do;
end.
"""


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native_bin',type=Path)
    args=parser.parse_args()
    original=args.native_bin.read_bytes()
    assert hashlib.sha256(original).hexdigest()==IMAGE_SHA256
    sites={}
    for line,address in ((2232,0x08005722),(2951,0x08007936)):
        instruction=original[address-FLASH_BASE:address-FLASH_BASE+2]
        assert instruction==b'\x00\xbf',(line,instruction.hex())
        sites[str(line)]={'address':f'0x{address:08X}','opcode':'BF00'}
    source=WORK/'inputs/CaseNopProbe.mpas'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(PROBE.replace('\n','\r\n').encode('ascii'))
    target=TARGETS['STM32F767ZI']
    native.WORK=WORK/'native'
    compiler=native.prepare_native(target)
    out,built=native.build_native(compiler,target,source,[])
    address=next(s['address'] for s in built['symbols'] if s['name']=='_Armed')
    expected=lambda:strings.native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
    values,trace=traced(strings,address,expected,expected_nops=3)
    assert values==EXPECTED,values
    report={'target':target.name,'hardwareTested':False,'originalSites':sites,
            'mPARM':{'values':values,'trace':trace,'binSha256':built['sha256']},'profiles':{}}
    for profile in ('debug','release'):
        out=WORK/profile
        built=apc.build(source,[],out,profile,target=target.name)
        symbols=[line.split() for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines()]
        address,=(int(fields[0],16) for fields in symbols if len(fields)==3 and fields[2].endswith('_$$_ARMED'))
        run=lambda:layout.observe(out,source.stem,len(EXPECTED),MARKER,target)
        (values,_),trace=traced(layout,address,run,expected_nops=3)
        assert values==EXPECTED,(profile,values)
        report['profiles'][profile]={'values':values,'trace':trace,'binSha256':built['sha256']}
    (ROOT/'reports/f767-case-nop-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(target.name,'three NOPs per native and ARM profile confirmed, state and flags preserved')


if __name__=='__main__':
    main()
