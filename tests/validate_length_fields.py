"""Focused regression for the bounded record Length change."""
from pathlib import Path
from datetime import datetime,timezone
import json,subprocess,sys,hashlib
from refresh_named_byte_regressions import images
ROOT=Path(__file__).resolve().parents[1]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    base=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    folder=ROOT/'build/length-field-validation';folder.mkdir(parents=True,exist_ok=True)
    tracked=['tests/validate_length_fields.py','tests/run_length_fields.py','tests/run_record_members.py','tests/run_record_strings.py','tests/run_record_layout.py','tests/run_targets.py','apc.py']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'tests').glob('test_*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'baselineCommit':base,'hardwareAccessed':False,
      'sourceHashes':{p:sha(ROOT/p) for p in tracked},'compilerSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
      'scope':'Targeted record/string/layout and six-CPU controls. Previous complete serial graph and comment-mode validation remain historical at their recorded revisions.','jobs':[]}
    output=ROOT/'reports/length-field-validation.json'
    jobs=[('unit-tests',None,['-m','unittest','discover','-s','tests','-p','test_*.py']),
      ('record-members','record-member-tests.json',['tests/run_record_members.py']),
      ('record-strings','record-string-tests.json',['tests/run_record_strings.py']),
      ('record-layout','record-layout-tests.json',['tests/run_record_layout.py']),
      ('targets','target-tests.json',['tests/run_targets.py'])]
    try:
        for name,result,args in jobs:
            print('Starting',name,flush=True);log=folder/(name+'.log')
            with log.open('wb') as stream:proc=subprocess.run([sys.executable,*args],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT)
            if proc.returncode:
                print(log.read_text(encoding='utf-8',errors='replace')[-6000:]);raise RuntimeError(name+' failed')
            row={'name':name,'log':str(log.relative_to(ROOT)),'logSha256':sha(log),'status':'passed'}
            if result:
                path=ROOT/'reports'/result;path.write_bytes(path.read_bytes().replace(b'\r\n',b'\n'))
                data=json.loads(path.read_bytes());assert data['status']=='passed'
                old=json.loads(subprocess.check_output(['git','show',base+':reports/'+result],cwd=ROOT))
                def hashes(d):
                    return {(t,k):v['sha256'] for t,x in d['targets'].items() for k,v in x['builds'].items()} if name=='targets' else images(d)
                assert hashes(data)==hashes(old),(name,'existing code changed')
                row.update(report=result,reportSha256=sha(path),unchangedImageEntries=len(hashes(data)))
            report['jobs'].append(row)
            output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
        own=json.loads((ROOT/'reports/length-field-tests.json').read_bytes())
        assert own['status']=='passed' and own['summary']=={'images':24,'checkedValues':408}
        assert all(sha(ROOT/p)==h for p,h in own['sourceHashes'].items())
        assert all(sha(ROOT/p)==h for p,h in own['inputHashes'].items())
        report['lengthFieldReportSha256']=sha(ROOT/'reports/length-field-tests.json')
        assert 'Ran 250 tests' in (folder/'unit-tests.log').read_text(encoding='utf-8')
        assert all(sha(ROOT/p)==h for p,h in report['sourceHashes'].items())
        report['summary']={'unitTests':250,'newImages':24,'newValues':408,'unchangedImageEntries':sum(j.get('unchangedImageEntries',0) for j in report['jobs']),'physicalRuns':0}
        report['status']='passed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(report['summary'])

if __name__=='__main__':main()
