"""Observe copied mikroPascal project-file/command-line unit visibility and comments.

No FPC build, no original project writes, no hardware access.
"""
from pathlib import Path
from datetime import datetime,timezone
import json,re,shutil,subprocess
import compare_targets as native
from run_record_strings import native_values
ROOT=native.ROOT;WORK=ROOT/'build/native-project-scope';NAME='NativeScopeProbe';MARKER=0x600D0099
ONE='unit NativeScopeOne;function ScopeF(X:word):word;var ScopeShared:word;implementation function ScopeF(X:word):word;begin result:=X*3+5;end;function HiddenF:word;begin result:=99;end;end.'
TWO='unit NativeScopeTwo;function ScopeF(X:word):word;implementation function ScopeF(X:word):word;begin result:=X+100;end;end.'

def scenarios():
    rows=[]
    for mode in ('main-cli-project-all','all-cli-project-all','main-cli-project-main'):
        for uses in ('','uses NativeScopeOne;'):
            rows.append(dict(name=mode+('-uses' if uses else '-no-uses'),uses=uses,mode=mode,body='ScopeShared:=13;Results[0]:=ScopeF(7);Results[1]:=ScopeShared;',units=[('NativeScopeOne',ONE)]))
    for uses in ('','uses NativeScopeOne;'):
        rows.append(dict(name='private'+('-uses' if uses else '-no-uses'),uses=uses,mode='all-cli-project-all',body='Results[0]:=HiddenF();Results[1]:=1;',units=[('NativeScopeOne',ONE)]))
    for order in (False,True):
        for uses in ('','uses NativeScopeOne;','uses NativeScopeTwo;'):
            units=[('NativeScopeOne',ONE),('NativeScopeTwo',TWO)]
            if order:units.reverse()
            rows.append(dict(name='duplicate-'+str(int(order))+'-'+str(len(rows)),uses=uses,mode='all-cli-project-all',body='Results[0]:=ScopeF(7);Results[1]:=1;',units=units))
    worker='unit NativeScopeWorker;function RunScope:word;implementation function RunScope:word;begin result:=ScopeF(7);end;end.'
    for mode,uses in [('all-cli-project-all',''),('all-cli-project-all','uses NativeScopeWorker;'),('main-cli-project-all','uses NativeScopeWorker;')]:
        rows.append(dict(name='worker-'+str(len(rows)),uses=uses,mode=mode,body='Results[0]:=RunScope();Results[1]:=1;',units=[('NativeScopeOne',ONE),('NativeScopeWorker',worker)]))
    rows.append(dict(name='unused-public-duplicate',uses='',mode='all-cli-project-all',body='Results[0]:=1;Results[1]:=1;',units=[('NativeScopeOne',ONE),('NativeScopeTwo',TWO)]))
    private=[]
    for name,value in [('A',17),('B',29)]:
        private.append(('NativePrivate'+name,f'unit NativePrivate{name};function Read{name}:word;implementation function SamePrivateName:word;begin result:={value};end;function Read{name}:word;begin result:=SamePrivateName();end;end.'))
    rows.append(dict(name='private-names-independent',uses='',mode='all-cli-project-all',body='Results[0]:=ReadA();Results[1]:=ReadB();',units=private))
    for location in ('public','implementation'):
        imported=worker.replace('unit NativeScopeWorker;', 'unit NativeScopeWorker;uses NativeScopeOne;') if location=='public' else worker.replace('implementation','implementation uses NativeScopeOne;')
        for mode,uses in [('all-cli-project-all',''),('main-cli-project-all','uses NativeScopeWorker;')]:
            rows.append(dict(name='worker-explicit-'+location+'-'+mode,uses=uses,mode=mode,body='Results[0]:=RunScope();Results[1]:=1;',units=[('NativeScopeOne',ONE),('NativeScopeWorker',imported)]))
        rows.append(dict(name='root-transitive-'+location,uses='uses NativeScopeWorker;',mode='main-cli-project-all',body='Results[0]:=ScopeF(7);Results[1]:=RunScope();',units=[('NativeScopeOne',ONE),('NativeScopeWorker',imported)]))
    for label,comment in [('brace','{ outer { ignored }'),('paren','(* outer (* ignored *)'),('mixed','{ outer (* ignored }')]:
        rows.append(dict(name='comment-'+label,uses='',mode='main-cli-project-main',comment=comment,body='Results[0]:=17;Results[1]:=29;',units=[]))
    for kind in ('constant','type','variable'):
        units=[]
        for suffix,value,typ in [('One',17,'word'),('Two',29,'byte')]:
            name='NativeCollision'+suffix
            if kind=='constant':code=f'unit {name};const Collision={value};implementation end.'
            elif kind=='type':code=f'unit {name};type Collision={typ};implementation end.'
            else:code=f'unit {name};var Collision:word;procedure Init{suffix};function Read{suffix}:word;implementation procedure Init{suffix};begin Collision:={value};end;function Read{suffix}:word;begin result:=Collision;end;end.'
            units.append((name,code))
        body={'constant':'Results[0]:=Collision;Results[1]:=1;',
              'type':'Results[0]:=SizeOf(Collision);Results[1]:=1;',
              'variable':'InitOne();InitTwo();Results[0]:=Collision;Collision:=37;Results[1]:=ReadOne()*100+ReadTwo();'}[kind]
        for reverse in (False,True):
            for label,uses in [('none',''),('one','uses NativeCollisionOne;'),('two','uses NativeCollisionTwo;')]:
                rows.append(dict(name=f'collision-{kind}-{int(reverse)}-{label}',uses=uses,mode='all-cli-project-all',body=body,units=units[::-1] if reverse else units))
    return rows

def main():
    target=native.TARGETS['STM32F401CC'];native.WORK=WORK;compiler=native.prepare_native(target)
    device,folder,libs=native.native_config(target);sha=native.sizes.sha
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'scope':'Isolated native compiler observations. No automatic import/namespace/comment policy change in the adapter.',
      'sourceHashes':{'tests/investigate_native_project_scope.py':sha(Path(__file__)),'tests/compare_targets.py':sha(ROOT/'tests/compare_targets.py'),'tests/run_record_strings.py':sha(ROOT/'tests/run_record_strings.py')},
      'compilerSha256':sha(compiler/'mPARM.exe'),'cases':[]}
    try:
        for case in scenarios():
            out=WORK/case['name'];out.mkdir(parents=True,exist_ok=True)
            text=f"program {NAME};{case['uses']}var Results:array[0..2]of dword;\n{case.get('comment','')}\nbegin {case['body']}Results[2]:=${MARKER:X};while true do;end.\n"
            main_source=out/f'{NAME}.mpas';main_source.write_bytes(text.replace('\n','\r\n').encode())
            units=[]
            for name,code in case['units']:
                path=out/(name+'.mpas');path.write_bytes((code+'\r\n').encode());units.append(path)
            selected=[main_source] if case['mode']=='main-cli-project-main' else [main_source,*units]
            project=out/f'{NAME}.mppar'
            project.write_bytes((f'[DEVICE]\r\nName={device}\r\nClock=16000000\r\n[FILES]\r\nCount={len(selected)}\r\n'+''.join(f'File{i}={p.name}\r\n' for i,p in enumerate(selected))).encode())
            argv=[str(compiler/'mPARM.exe'),'-RA','-MSF','-DBG','-LHF','-BIN','-p'+device,'-fo16','-N'+str(project)]
            argv+=['-SP'+str(p)+'\\' for p in (compiler/'Defs',compiler/'Uses'/folder,out)]+libs+[main_source.name]
            if case['mode']=='all-cli-project-all':argv.extend(p.name for p in units)
            proc=subprocess.run(argv,cwd=out,capture_output=True,timeout=60)
            log=(proc.stdout+proc.stderr).decode('cp1251',errors='replace').replace('\x00','');logfile=out/'compiler.log';logfile.write_bytes(log.encode())
            row={'case':case['name'],'mode':case['mode'],'uses':case['uses'],'unitOrder':[p.name for p in units],
              'command':argv,'sourceHashes':{p.relative_to(ROOT).as_posix():sha(p) for p in [main_source,*units,project]},'logSha256':sha(logfile),
              'compiled':proc.returncode==0 and 'Project Linked Successfully' in log}
            if row['compiled']:
                listing=(out/f'{NAME}.lst').read_text(encoding='cp1251')
                symbols=[{'address':int(a,16),'bytes':int(n),'name':s} for a,n,s in re.findall(r'^(0x[\dA-Fa-f]+)\s+\[(\d+)\]\s+(\S+)',listing,re.M)]
                values=native_values(out,{'symbols':symbols},target,compiler,NAME,2,MARKER)
                row.update(values=values,imageSha256=sha(out/f'{NAME}.bin'),listingSha256=sha(out/f'{NAME}.lst'))
            else:row['diagnostic']=log[-3500:]
            report['cases'].append(row);print(case['name'],row['compiled'],row.get('values',row['diagnostic'][-140:] if 'diagnostic' in row else ''),flush=True)
        report['status']='observed native behavior';report['summary']={'cases':len(report['cases']),'compiled':sum(r['compiled'] for r in report['cases'])}
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:(ROOT/'reports/native-project-scope-investigation.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
