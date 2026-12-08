"""Paired reproduction and ARM execution for non-nested legacy comments."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,json,hashlib
import apc
from compat.targets import TARGETS
from run_record_layout import observe
from emulator_version import engine_info
ROOT=Path(__file__).resolve().parents[1];WORK=ROOT/'build/comment-mode-tests'
MARKER=0x600D009A;EXPECTED=[17,29,123,125,40,41,97]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def prepare():
    prefix='{ before module { ignored }\n(* before module (* ignored *)\n'
    declarations='const C:array[0..3]of byte=(\'{\',\'}\',\'(\',\')\');\n{$include "CommentValues.inc"}\n'
    operations='''{ outer { ignored }
Results[0]:=17;
(* outer (* ignored *)
Results[1]:=29;
{ mixed (* ignored }
Results[2]:=C[0];Results[3]:=C[1];
(* mixed { ignored *)
Results[4]:=C[2];Results[5]:=C[3];
{ ignored {$fatal inert }
Results[6]:=IncludedValue;
{$ifdef COMMENT_BAD}asm{$endif}
Results[7]:=$600D009A;
'''
    sources={'CommentProgram':prefix+'program (* header (* ignored *) CommentProgram;\n'+declarations+'var Results:array[0..7]of dword;\nbegin\n'+operations+'while true do;end.\n'}
    for form,interface in [('Implicit',''),('Explicit','interface\n')]:
        unit='Comment'+form+'Worker';name='Comment'+form+'Program'
        sources[unit]=prefix+'unit '+unit+';\n'+interface+'procedure Run;\nfunction ReadItem(I:word):dword;\nimplementation\n'+declarations+'var Stored:array[0..7]of dword;\nprocedure Run;begin\n'+operations.replace('Results','Stored')+'end;\nfunction ReadItem(I:word):dword;begin result:=Stored[I];end;end.\n'
        # Keep the caller ordinary: a before-phase failure must reach the unit.
        sources[name]='program '+name+';uses '+unit+';\nvar Results:array[0..7]of dword;I:word;\nbegin Run();for I:=0 to 6 do Results[I]:=ReadItem(I);Results[7]:=$600D009A;while true do;end.\n'
    folder=WORK/'inputs';folder.mkdir(parents=True,exist_ok=True)
    paths={}
    for name,text in sources.items():
        p=folder/(name+'.mpas');p.write_bytes(text.replace('\n','\r\n').encode('ascii'));paths[name]=p
    include=folder/'CommentValues.inc'
    include.write_bytes(b'{ include { ignored }\r\nconst IncludedValue=97;\r\n')
    return paths,include

def main(phase):
    paths,include=prepare()
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'phase':phase,
      'hardwareTested':False,'emulator':engine_info(),'compilerSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
      'sourceHashes':{p:sha(ROOT/p) for p in ['tests/run_comment_modes.py','compat/frontend.py','compat/preprocessor.py','apc.py','tests/run_record_layout.py']},
      'inputHashes':{str(p.relative_to(ROOT)):sha(p) for p in [*paths.values(),include]},'cases':[],'negative':[],
      'scope':'Legacy comments preserved verbatim; ARM emulator execution, no hardware or peripheral access.'}
    try:
        for target in TARGETS.values():
            for form in ('Program','ImplicitProgram','ExplicitProgram'):
                name='Comment'+form;units=[] if form=='Program' else [paths['Comment'+form.replace('Program','Worker')]]
                for profile in ('debug','release'):
                    out=WORK/phase/target.name/form/profile
                    row={'target':target.name,'form':form,'profile':profile}
                    try:built=apc.build(paths[name],units,out,profile,target=target.name)
                    except RuntimeError as exc:
                        if phase!='before':raise
                        assert 'Unexpected end of file' in str(exc),str(exc)
                        row.update(status='reproduced rejection',diagnostic=str(exc))
                    else:
                        assert phase=='after','Old comment mismatch was not reproduced'
                        values,stats=observe(out,name,len(EXPECTED),MARKER,target)
                        assert values==EXPECTED,(row,values)
                        row.update(status='passed',values=values,imageSha256=built['sha256'],flashBytes=built['flashBytes'],staticRamBytes=built['staticRamBytes'],execution=stats)
                    report['cases'].append(row)
                print(target.name,form,phase,'checked',flush=True)
        if phase=='after':
            for form in ('program','unit'):
                bad=WORK/'inputs'/('CommentBad'+form+'.mpas')
                body='{ outer { ignored }\n'+('program CommentBadprogram;\nbegin\n' if form=='program' else 'unit CommentBadunit;procedure Run;implementation\nprocedure Run;\nbegin\n')+'  Missing := 1;\nend;'+('end.' if form=='unit' else '.')+'\n'
                # Program final terminator is END.; units also need module END.
                if form=='program':body=body.replace('end;.','end.')
                bad.write_bytes(body.replace('\n','\r\n').encode())
                if form=='unit':
                    caller=WORK/'inputs/CommentBadCaller.mpas'
                    caller.write_bytes(b'program CommentBadCaller;uses CommentBadunit;begin Run();end.\r\n')
                    report['inputHashes'][str(caller.relative_to(ROOT))]=sha(caller)
                report['inputHashes'][str(bad.relative_to(ROOT))]=sha(bad)
                for profile in ('debug','release'):
                    try:apc.build(bad if form=='program' else caller,[] if form=='program' else [bad],WORK/'diagnostics'/form/profile,profile,target='STM32F401CC')
                    except RuntimeError as exc:
                        line=4 if form=='program' else 5
                        assert f'{bad}({line},3)' in str(exc) and 'Identifier not found "Missing"' in str(exc),str(exc)
                        report['negative'].append({'form':form,'profile':profile,'line':line,'column':3,'diagnostic':str(exc)})
                    else:raise AssertionError('Undefined identifier accepted')
        report['status']='reproduced' if phase=='before' else 'passed'
        report['summary']={'cases':len(report['cases']),'values':sum(len(c.get('values',[])) for c in report['cases'])}
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:(ROOT/'reports'/('comment-modes-'+phase+'.json')).write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--phase',required=True,choices=('before','after'));main(p.parse_args().phase)
