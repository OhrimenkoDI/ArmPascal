"""Targeted lexical regression; does not claim a fresh full 72-job graph."""
from pathlib import Path
from datetime import datetime,timezone
import json,subprocess,sys,hashlib
ROOT=Path(__file__).resolve().parents[1]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    base=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    folder=ROOT/'build/comment-mode-validation';folder.mkdir(parents=True,exist_ok=True)
    before=json.loads((ROOT/'reports/comment-modes-before.json').read_bytes())
    assert before['status']=='reproduced' and before['summary']['cases']==36
    assert before['sourceHashes']['compat/frontend.py']!=sha(ROOT/'compat/frontend.py')
    tracked=['tests/validate_comment_modes.py','tests/run_comment_modes.py','tests/investigate_f401_explicit_imports.py','tests/run_targets.py','tests/run_serial_sbits.py','tests/check_systick_projects.py','tests/verify_native_project_scope.py','apc.py']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'tests').glob('test_*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'baselineCommit':base,
      'hardwareAccessed':False,'scope':'Targeted tests after a lexer-mode correction. Previous complete serial-sbit graph is historical at the baseline commit; it is not claimed to have been rerun.',
      'sourceHashes':{p:sha(ROOT/p) for p in tracked},'compilerSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
      'beforeReportSha256':sha(ROOT/'reports/comment-modes-before.json'),'jobs':[]}
    output=ROOT/'reports/comment-mode-validation.json'
    def save():output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
    jobs=[('unit-tests',None,['-m','unittest','discover','-s','tests','-p','test_*.py']),
      ('comments','comment-modes-after.json',['tests/run_comment_modes.py','--phase','after']),
      ('targets','target-tests.json',['tests/run_targets.py']),
      ('serial-sbits','serial-sbit-tests.json',['tests/run_serial_sbits.py']),
      ('full-project-attempts','systick-project-attempts.json',['tests/check_systick_projects.py']),
      ('explicit-import-experiment','f401-explicit-imports-investigation.json',['tests/investigate_f401_explicit_imports.py']),
      ('native-evidence',None,['tests/verify_native_project_scope.py'])]
    try:
        for name,result,args in jobs:
            print('Starting',name,flush=True);log=folder/(name+'.log')
            with log.open('wb') as stream:proc=subprocess.run([sys.executable,*args],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT)
            if proc.returncode:
                print(log.read_text(encoding='utf-8',errors='replace')[-6000:]);raise RuntimeError(name+' failed')
            row={'name':name,'log':str(log.relative_to(ROOT)),'logSha256':sha(log)}
            if result:
                path=ROOT/'reports'/result;path.write_bytes(path.read_bytes().replace(b'\r\n',b'\n'))
                data=json.loads(path.read_bytes());assert data['status'] not in ('running','failed')
                row.update(report=result,reportSha256=sha(path),status=data['status'])
            else:row['status']='passed'
            report['jobs'].append(row);save()
        comments=json.loads((ROOT/'reports/comment-modes-after.json').read_bytes())
        assert comments['status']=='passed' and comments['summary']=={'cases':36,'values':252} and len(comments['negative'])==4
        def historical(name):return json.loads(subprocess.check_output(['git','show',base+':reports/'+name],cwd=ROOT))
        old=historical('target-tests.json');new=json.loads((ROOT/'reports/target-tests.json').read_bytes())
        target_images=lambda d:{(t,k):v['sha256'] for t,x in d['targets'].items() for k,v in x['builds'].items()}
        assert target_images(old)==target_images(new)
        old=historical('serial-sbit-tests.json');new=json.loads((ROOT/'reports/serial-sbit-tests.json').read_bytes())
        serial_images=lambda d:{(x['target'],x['profile']):x['imageSha256'] for x in d['images']}
        assert serial_images(old)==serial_images(new)
        report['summary']={'unitTests':245,'commentImages':36,'commentValues':252,'diagnosticsChecked':4,'unchangedControlImages':len(target_images(historical('target-tests.json'))),'unchangedSerialImages':len(serial_images(new)),'physicalRuns':0}
        assert 'Ran 245 tests' in (folder/'unit-tests.log').read_text(encoding='utf-8')
        assert all(sha(ROOT/p)==h for p,h in report['sourceHashes'].items())
        report['status']='passed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:save()
    print(report['summary'])

if __name__=='__main__':main()
