"""Verify Ethernet packet stride from a typed count imported through USES."""
import json

import apc
import compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values


ROOT=native.ROOT
WORK=ROOT/'build/f767-imported-array-count'
MARKER=0x600D0085
EXPECTED=[1524,1528,4,1528,3056,0x81,0xFD,0x55667788,0xCAFE]
SIZES="""unit WireSizes;
const PacketCapacity:DWord=1524;
implementation
end.
"""
PROBE="""program PacketSizeAudit;
uses WireSizes;
type TPacket=record Len:dword; Buf:array[PacketCapacity] of byte; end;
     TPair=record Recv,Snd:TPacket; GuardWord:dword;end;
var Pkts:TPair; Results:array[0..9] of dword;
begin
  Pkts.Recv.Len:=$11223344; Pkts.Snd.Len:=$55667788; Pkts.GuardWord:=$CAFE;
  Pkts.Recv.Buf[0]:=$3A; Pkts.Recv.Buf[1523]:=$81; Pkts.Snd.Buf[0]:=$FD;
  Results[0]:=SizeOf(Pkts.Recv.Buf); Results[1]:=SizeOf(TPacket);
  Results[2]:=DWord(@Pkts.Recv.Buf)-DWord(@Pkts.Recv);
  Results[3]:=DWord(@Pkts.Snd)-DWord(@Pkts); Results[4]:=DWord(@Pkts.GuardWord)-DWord(@Pkts);
  Results[5]:=Pkts.Recv.Buf[1523]; Results[6]:=Pkts.Snd.Buf[0];
  Results[7]:=Pkts.Snd.Len; Results[8]:=Pkts.GuardWord; Results[9]:=$600D0085;
  while true do;
end.
"""


def main():
    inputs=WORK/'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    source,unit=inputs/'PacketSizeAudit.mpas',inputs/'WireSizes.mpas'
    for path,text in ((source,PROBE),(unit,SIZES)):
        path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    target=TARGETS['STM32F767ZI']
    native.WORK=WORK/'native'
    compiler=native.prepare_native(target)
    out,built=native.build_native(compiler,target,source,[unit])
    values=native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
    assert values==EXPECTED,('mPARM',values,EXPECTED)
    result={'target':target.name,'hardwareTested':False,
            'mPARM':{'values':values,'binSha256':built['sha256']},'profiles':{}}
    for profile in ('debug','release'):
        out=WORK/profile
        built=apc.build(source,[unit],out,profile,target=target.name)
        values,stats=observe(out,source.stem,len(EXPECTED),MARKER,target)
        assert values==EXPECTED,(profile,values,EXPECTED)
        generated=(out/'generated'/(source.stem+'.pas')).read_text(encoding='utf-8')
        assert 'Buf:array[0..1523] of byte' in generated
        result['profiles'][profile]={'values':values,'execution':stats,'binSha256':built['sha256']}
    (ROOT/'reports/f767-imported-array-count-tests.json').write_text(
        json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(target.name,len(EXPECTED),'array sizes and addresses match mPARM and ARM Debug/Release')


if __name__=='__main__':
    main()
