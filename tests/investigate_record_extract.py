"""Isolate record field extraction; preserves mismatches rather than accepting them."""
import json, hashlib
from datetime import datetime, timezone
from unittest.mock import patch
import apc
import compat.armbuild as arm
import run_record_layout as layout
from compat.targets import TARGETS

ROOT=apc.ROOT; WORK=ROOT/'build/record-extract-investigation'; MARKER=0x600D0092
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
SOURCE='''program RecordExtractProbe;
type TWords=record A,B,C,D:word;end;
     TBytes=record A,B,C,D:byte;end;
var W:TWords;B:TBytes;Results:array[0..27]of dword;
function HighWord(P:TWords):word;begin Result:=P.B;end;
function LastWord(P:TWords):word;begin Result:=P.D;end;
procedure ReadValue(P:TWords);
begin Results[0]:=P.A;Results[1]:=P.B;Results[2]:=P.C;Results[3]:=P.D;
 Results[4]:=0;if P.B=$3344 then Results[4]:=1;
 Results[5]:=0;if P.D=$7788 then Results[5]:=1;end;
procedure ReadVar(var P:TWords);
begin Results[6]:=P.A;Results[7]:=P.B;Results[8]:=P.C;Results[9]:=P.D;end;
procedure ReadBytes(P:TBytes);
begin Results[12]:=P.A;Results[13]:=P.B;Results[14]:=P.C;Results[15]:=P.D;
 Results[16]:=word(P.B);Results[17]:=word(P.C);Results[18]:=word(P.D);
 Results[19]:=0;if P.B=$34 then Results[19]:=1;
 Results[20]:=0;if P.C=$56 then Results[20]:=1;
 Results[21]:=0;if P.D=$78 then Results[21]:=1;end;
function ByteTwo(P:TBytes):byte;begin Result:=P.B;end;
function ByteThree(P:TBytes):byte;begin Result:=P.C;end;
function ByteFour(P:TBytes):byte;begin Result:=P.D;end;
begin
 W.A:=$1122;W.B:=$3344;W.C:=$5566;W.D:=$7788;
 B.A:=$12;B.B:=$34;B.C:=$56;B.D:=$78;
 ReadValue(W);ReadVar(W);Results[10]:=HighWord(W);Results[11]:=LastWord(W);
 ReadBytes(B);Results[22]:=ByteTwo(B);Results[23]:=ByteThree(B);Results[24]:=ByteFour(B);
 Results[25]:=SizeOf(TWords);Results[26]:=SizeOf(TBytes);
 Results[27]:=$600D0092;while true do;end.
'''
EXPECTED=[0x1122,0x3344,0x5566,0x7788,1,1,0x1122,0x3344,0x5566,0x7788,0x3344,0x7788,
          0x12,0x34,0x56,0x78,0x34,0x56,0x78,1,1,1,0x34,0x56,0x78,8,4]

def main():
    source=WORK/'input/RecordExtractProbe.mpas';source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    modes={'debug':[],'release':[],'nopeephole':['-OoNOPEEPHOLE'],'noregvar':['-OoNOREGVAR'],'level1':['-O1']}
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
            'compilerSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'expected':EXPECTED,'sourceSha256':sha(source),'images':[]}
    original=arm.build
    try:
        for target in ('STM32G030F6','STM32F401CC','STM32H743VI'):
            for mode,extra in modes.items():
                def build(cfg,profile,backend):
                    checked=backend.checked
                    def check(args,*rest,**kwargs):
                        if str(args[0])==str(cfg['compiler']):args=[*args[:6],*extra,*args[6:]]
                        return checked(args,*rest,**kwargs)
                    with patch.object(backend,'checked',check):return original(cfg,profile,backend)
                out=WORK/target/mode
                with patch.object(arm,'build',build):built=apc.build(source,[],out,'debug' if mode=='debug' else 'release',target=target)
                actual,stats=layout.observe(out,source.stem,len(EXPECTED),MARKER,TARGETS[target])
                row={'target':target,'mode':mode,'extraOptions':extra,'imageSha256':built['sha256'],'actual':actual,
                     'matchesExpected':actual==EXPECTED,'mismatches':[(i,a,b) for i,(a,b) in enumerate(zip(actual,EXPECTED)) if a!=b],
                     'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats}
                report['images'].append(row);print(target,mode,row['matchesExpected'],row['mismatches'],flush=True)
        report['status']='investigation complete; mismatches recorded'
    finally:(WORK/'report.json').write_text(json.dumps(report,indent=2)+'\n')
if __name__=='__main__':main()
