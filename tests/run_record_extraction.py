"""Regress byte/halfword extraction, including rotated UXTB/UXTH optimizations."""
import argparse,hashlib,json
from datetime import datetime,timezone
import apc
import run_record_layout as layout
from compat.targets import TARGETS
from emulator_version import engine_info

ROOT=apc.ROOT;WORK=ROOT/'build/record-extraction-tests';MARKER=0x600D0093
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
WORDS=[0x1122,0x3344,0x5566,0x7788,0,1,127,128,255,256,257,32767,32768,65534,65535,0xABCD]
ROWS=[tuple(WORDS[(i+j*3)%len(WORDS)] for j in range(4)) for i in range(len(WORDS))]

def prepare():
    expected=[]
    for a,b,c,d in ROWS:
        bs=[a&255,a>>8,b&255,b>>8]
        expected.extend([a,b,c,d,b,d,b,d,*bs,*bs[1:],b,d,*bs[1:],int(b!=a and d!=c)])
    assert len(expected)==len(ROWS)*21
    literals=','.join(str(v) for row in ROWS for v in row)
    text=f'''program RecordExtractionProbe;
type TWords=record A,B,C,D:word;end;
     TBytes=record A,B,C,D:byte;end;
const Inputs:array[{len(ROWS)*4}]of word=({literals});
var W:TWords;B:TBytes;Results:array[0..{len(expected)}]of dword;
  I,Base,Cursor:word;WordSink1,WordSink2:word;ByteSink1,ByteSink2,ByteSink3:byte;
function HighWord(P:TWords):word;begin Result:=P.B;end;
function LastWord(P:TWords):word;begin Result:=P.D;end;
procedure StoreWords(P:TWords);begin WordSink1:=P.B;WordSink2:=P.D;end;
procedure StoreBytes(P:TBytes);begin ByteSink1:=P.B;ByteSink2:=P.C;ByteSink3:=P.D;end;
function ShiftWord(P:dword):word;begin Result:=word(P shr 16);end;
function ShiftByte8(P:dword):byte;begin Result:=byte(P shr 8);end;
function ShiftByte16(P:dword):byte;begin Result:=byte(P shr 16);end;
function ShiftByte24(P:dword):byte;begin Result:=byte(P shr 24);end;
procedure ReadWords(P:TWords);
begin Results[Cursor]:=P.A;Inc(Cursor);Results[Cursor]:=P.B;Inc(Cursor);
 Results[Cursor]:=P.C;Inc(Cursor);Results[Cursor]:=P.D;Inc(Cursor);end;
procedure ReadBytes(P:TBytes);
begin Results[Cursor]:=word(P.A);Inc(Cursor);Results[Cursor]:=word(P.B);Inc(Cursor);
 Results[Cursor]:=word(P.C);Inc(Cursor);Results[Cursor]:=word(P.D);Inc(Cursor);end;
function CompareWords(P:TWords):boolean;begin Result:=(P.B<>P.A)and(P.D<>P.C);end;
begin Cursor:=0;
 for I:=0 to {len(ROWS)-1} do begin
  Base:=I*4;W.A:=Inputs[Base];W.B:=Inputs[Base+1];W.C:=Inputs[Base+2];W.D:=Inputs[Base+3];
  B.A:=byte(W.A);B.B:=byte(W.A shr 8);B.C:=byte(W.B);B.D:=byte(W.B shr 8);
  ReadWords(W);Results[Cursor]:=HighWord(W);Inc(Cursor);Results[Cursor]:=LastWord(W);Inc(Cursor);
  WordSink1:=$DEAD;WordSink2:=$BEEF;StoreWords(W);
  Results[Cursor]:=WordSink1;Inc(Cursor);Results[Cursor]:=WordSink2;Inc(Cursor);
  ReadBytes(B);ByteSink1:=$A5;ByteSink2:=$5A;ByteSink3:=$CC;StoreBytes(B);
  Results[Cursor]:=ByteSink1;Inc(Cursor);Results[Cursor]:=ByteSink2;Inc(Cursor);Results[Cursor]:=ByteSink3;Inc(Cursor);
  Results[Cursor]:=ShiftWord(dword(W.A)or(dword(W.B)shl 16));Inc(Cursor);
  Results[Cursor]:=ShiftWord(dword(W.C)or(dword(W.D)shl 16));Inc(Cursor);
  Results[Cursor]:=ShiftByte8(dword(W.A)or(dword(W.B)shl 16));Inc(Cursor);
  Results[Cursor]:=ShiftByte16(dword(W.A)or(dword(W.B)shl 16));Inc(Cursor);
  Results[Cursor]:=ShiftByte24(dword(W.A)or(dword(W.B)shl 16));Inc(Cursor);
  Results[Cursor]:=0;if CompareWords(W)then Results[Cursor]:=1;Inc(Cursor);
 end;
 Results[{len(expected)}]:=${MARKER:X};while true do;end.
'''
    path=WORK/'input/RecordExtractionProbe.mpas';path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(text.replace('\n','\r\n').encode('ascii'));return path,expected

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=('before','after'),required=True)
    parser.add_argument('--hardware',action='store_true');args=parser.parse_args()
    source,expected=prepare();output=ROOT/'reports'/f'record-extraction-{args.phase}.json'
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'phase':args.phase,
        'hardwareTested':False,'scope':'RAM calculations only; record value parameters and integer extraction. Before phase records defects; after phase requires independent integer oracle.',
        'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'emulator':engine_info(),
        'sourceHashes':{'tests/run_record_extraction.py':sha(ROOT/'tests/run_record_extraction.py')},
        'probeSha256':sha(source),'inputs':ROWS,'expected':expected,'images':[]}
    try:
        for target in TARGETS.values():
            for profile in ('debug','release'):
                out=WORK/args.phase/target.name/profile;built=apc.build(source,[],out,profile,target=target.name)
                actual,stats=layout.observe(out,source.stem,len(expected),MARKER,target)
                row={'target':target.name,'profile':profile,'imageSha256':built['sha256'],'matchesExpected':actual==expected,
                     'actual':actual,'mismatches':[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b],
                     'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats}
                report['images'].append(row)
                if args.hardware and target.name=='STM32F401CC':
                    import f401_flash_runner as flash
                    symbols={p[2]:int(p[0],16) for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
                    addresses=[v for k,v in symbols.items() if k.endswith('_$$_RESULTS')];assert len(addresses)==1
                    observed,metadata=flash.run(out/(source.stem+'.bin'),symbols,addresses[0],len(expected)+1,out/'hardware')
                    row['hardware']={'metadata':metadata,'actual':observed[:-1],'completion':observed[-1],'matchesExpected':observed[:-1]==expected}
                    report['hardwareTested']=True
                    assert observed==[*actual,MARKER],('hardware/emulation mismatch',target.name,profile)
                print(target.name,profile,'oracle',actual==expected,'mismatches',len(row['mismatches']),flush=True)
                if args.phase=='after':assert actual==expected,row['mismatches'][:12]
        if args.phase=='before':
            assert all(r['matchesExpected']==(r['profile']=='debug' or r['target']=='STM32G030F6') for r in report['images'])
        report['status']='passed' if args.phase=='after' else 'completed investigation; optimized Thumb2 defects reproduced'
        report['summary']={'images':len(report['images']),'checkedValues':len(expected)*len(report['images']),
            'mismatches':sum(len(r['mismatches']) for r in report['images']),
            'hardwareValues':sum(len(r['hardware']['actual']) for r in report['images'] if 'hardware'in r)}
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
