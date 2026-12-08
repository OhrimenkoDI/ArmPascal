"""Ordinary Length fields, builtin Length and layout checks on actual ARM code."""
from pathlib import Path
from datetime import datetime,timezone
import json,hashlib
import apc,compare_targets as native
from compat.targets import TARGETS
from run_record_layout import observe
from run_record_strings import native_values
from emulator_version import engine_info
ROOT=apc.ROOT;WORK=ROOT/'build/length-field-tests';MARKER=0x600D009B
EXPECTED=[6,2,0x1234,0x1237,4,1,0xBEEF,0xBEF2,0xA5,0x5A,2,0xCD,0xAB,0xABCD,3,3,4]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def prepare():
    declarations='''type
TN=record A:byte;Length:word;Z:byte;end;
TP=packed record A:byte;Length:word;Z:byte;end;
TU=record case byte of 0:(Length:word);1:(LowByte,HighByte:byte);end;
'''
    signatures='procedure Update(var NormalValue:TN);\nprocedure UpdatePacked(var PackedValue:TP);\nprocedure BumpWord(var WordValue:word);\n'
    routines='''procedure Update(var NormalValue:TN);begin NormalValue.Length:=NormalValue.Length+3;end;
procedure UpdatePacked(var PackedValue:TP);begin PackedValue.Length:=PackedValue.Length+3;end;
procedure BumpWord(var WordValue:word);begin Inc(WordValue);end;
'''
    variables='var Results:array[0..17]of dword;N:TN;P:TP;U:TU;S:string[8];\n'
    body='''begin
N.A:=$A5;N.Length:=$1234;N.Z:=$5A;
Results[0]:=SizeOf(N);Results[1]:=dword(@N.Length)-dword(@N);
Results[2]:=N.Length;Update(N);Results[3]:=N.Length;
P.A:=$A5;P.Length:=$BEEF;P.Z:=$5A;
Results[4]:=SizeOf(P);Results[5]:=dword(@P.Length)-dword(@P);
Results[6]:=P.Length;UpdatePacked(P);Results[7]:=P.Length;
Results[8]:=P.A;Results[9]:=P.Z;
U.Length:=$ABCD;Results[10]:=SizeOf(U);Results[11]:=U.LowByte;
Results[12]:=U.HighByte;Results[13]:=U.Length;
S:='abc';Results[14]:=Length(S);N.Length:=Length(S);Results[15]:=N.Length;
BumpWord(N.Length);Results[16]:=N.Length;
Results[17]:=$600D009B;while true do;end.
'''
    texts={'LengthFieldProbe':'program LengthFieldProbe;\n'+declarations+variables+routines+body,
      'LengthFieldTypes':'unit LengthFieldTypes;\n'+declarations+signatures+'implementation\n'+routines+'end.\n',
      'LengthFieldImportProbe':'program LengthFieldImportProbe;uses LengthFieldTypes;\n'+variables+body,
      'NativeLengthFieldProbe':'program NativeLengthFieldProbe;type R=record Length:word;end;var V:R;Results:array[0..2]of dword;begin V.Length:=8;Results[0]:=V.Length;Results[1]:=SizeOf(V);Results[2]:=$600D009B;while true do;end.\n'}
    folder=WORK/'inputs';folder.mkdir(parents=True,exist_ok=True);paths={}
    for name,text in texts.items():
        p=folder/(name+'.mpas');p.write_bytes(text.replace('\n','\r\n').encode('ascii'));paths[name]=p
    return paths

def main():
    paths=prepare();tracked=['tests/run_length_fields.py','tests/run_record_layout.py','tests/run_record_strings.py','tests/compare_targets.py','apc.py']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'compilerSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'emulator':engine_info(),
      'sourceHashes':{p:sha(ROOT/p) for p in tracked},'inputHashes':{str(p.relative_to(ROOT)):sha(p) for p in paths.values()},
      'expected':EXPECTED,'images':[],'scope':'Named record Length fields only; packed/variant layout independently specified. No pointer/WITH/general shadowing expansion and no peripheral access.'}
    try:
        target=TARGETS['STM32F401CC'];native.WORK=WORK/'native';compiler=native.prepare_native(target)
        out,built=native.build_native(compiler,target,paths['NativeLengthFieldProbe'],[])
        values=native_values(out,built,target,compiler,'NativeLengthFieldProbe',2,MARKER)
        assert values==[8,2],values
        report['native']={'target':target.name,'values':values,'imageSha256':built['sha256'],'compilerSha256':sha(compiler/'mPARM.exe'),'scope':'Ordinary scalar Length field only; packed/variant records are not claimed as native compatibility.'}
        for target in TARGETS.values():
            for name in ('LengthFieldProbe','LengthFieldImportProbe'):
                for profile in ('debug','release'):
                    units=[] if name=='LengthFieldProbe' else [paths['LengthFieldTypes']]
                    out=WORK/target.name/name/profile;built=apc.build(paths[name],units,out,profile,target=target.name)
                    values,stats=observe(out,name,len(EXPECTED),MARKER,target)
                    assert values==EXPECTED,(target.name,name,profile,values)
                    report['images'].append({'target':target.name,'probe':name,'profile':profile,'imageSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'values':values,'execution':stats})
                print(target.name,name,'Debug/Release passed',flush=True)
        report['status']='passed';report['summary']={'images':len(report['images']),'checkedValues':sum(len(x['values']) for x in report['images'])}
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:(ROOT/'reports/length-field-tests.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()
