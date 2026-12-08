"""Thumb1 long frames, stacked arguments, recursion and caller state; no MMIO."""
from pathlib import Path
from datetime import datetime,timezone
import json,hashlib
import apc
from compat.targets import TARGETS
from run_record_layout import observe
from emulator_version import engine_info
ROOT=Path(__file__).resolve().parents[1];WORK=ROOT/'build/thumb-stack-tests';MARKER=0x600D0071
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def prepare(count,incoming):
    name='StackProbe'+str(count)+('Args' if incoming else 'Plain')
    params='(A,B,C,D,E,F:dword)' if incoming else ''
    check='Check((A=11)and(B=22)and(C=33)and(D=44)and(E=55)and(F=66));' if incoming else ''
    calls='\n'.join('Check(Same(G,H));' for _ in range(count))
    code=f'''program {name};
type TData=record A,B,C,D,E,F,G,H,I,J:dword;end;
var G,H:TData;Results:array[0..3]of dword;
procedure Check(V:boolean);begin if not V then inc(Results[0]);end;
function Same(A,B:TData):boolean;
begin result:=(A.A=B.A)and(A.B=B.B)and(A.C=B.C)and(A.D=B.D)and(A.E=B.E)and(A.F=B.F)and(A.G=B.G)and(A.H=B.H)and(A.I=B.I)and(A.J=B.J);end;
procedure LongProc{params};
var Local:TData;Canary:dword;
begin Canary:=$12345678;Local:=G;{check}
{calls}
Check(Canary=$12345678);Check(Same(Local,G));{check}
Results[1]:=$31415926;end;
begin G.A:=17;G.J:=99;H:=G;LongProc{'(11,22,33,44,55,66)' if incoming else ''};Results[2]:=$27182818;Results[3]:=$600D0071;while true do;end.
'''
    path=WORK/'input'/(name+'.mpas');path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(code.replace('\n','\r\n').encode());return path,[0,0x31415926,0x27182818]

def main():
    tracked=['tests/run_thumb_stack.py','tests/run_record_layout.py','tests/fixtures/ThumbStackABIProbe.mpas','tests/fixtures/ThumbIndexProbe.mpas',
      'fpc-arm/patch_thumb_stack.py','fpc-arm/rebuild_toolchain.py','fpc-arm/fpc-3.2.2-g030.patch','apc.py']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'sourceHashes':{p:sha(ROOT/p) for p in tracked},
      'scope':'Actual ARM instructions in emulator. 8/32/64/128 repeated by-value record calls, with and without stacked parameters; large frames, recursive calls, open array, stacked VAR/QWord and hidden record result. No physical M0+ test.',
      'emulator':engine_info(),'images':[]}
    output=ROOT/'reports/thumb-stack-tests.json'
    probes=[prepare(n,p) for n in (8,32,64,128) for p in (False,True)]
    probes.append((ROOT/'tests/fixtures/ThumbStackABIProbe.mpas',[0,0x31415926,0x27182818]))
    probes.append((ROOT/'tests/fixtures/ThumbIndexProbe.mpas',[0x12345678,17,32,99]))
    try:
        for target in TARGETS.values():
            for source,expected in probes:
                for profile in ('debug','release'):
                    out=WORK/target.name/source.stem/profile;built=apc.build(source,[],out,profile,target=target.name)
                    actual,stats=observe(out,source.stem,len(expected),MARKER,target)
                    assert actual==expected,(target.name,source.name,profile,actual,expected)
                    report['images'].append({'target':target.name,'probe':source.stem,'profile':profile,'sourceSha256':sha(source),
                      'imageSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],
                      'actual':actual,'expected':expected,'execution':stats})
            print(target.name,'stack/argument probes passed Debug/Release',flush=True)
        report['status']='passed';report['summary']={'images':len(report['images']),'checkedValues':sum(len(r['expected']) for r in report['images'])}
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
