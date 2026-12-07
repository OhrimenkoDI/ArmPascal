"""Additional const/string/core regressions after record constants; no hardware access."""
import json,subprocess,sys,hashlib
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];BASE='53801339b91ddf26e1bb64f150325a3270451c56'
JOBS=[('local-lifetime-tests.json','run_local_lifetimes.py'),
      ('with-investigation.json','investigate_with.py'),
      ('record-layout-tests.json','run_record_layout.py'),
      ('operator-tests.json','run_operators.py'),
      ('string-constant-tests.json','run_string_constants.py'),
      ('record-string-tests.json','run_record_strings.py'),
      ('nvic-tests.json','run_nvic.py'),('systick-tests.json','run_systick.py'),
      ('systick-legacy-tests.json','run_systick_legacy.py'),
      ('hardware-f401-systick-builds.json','run_hardware_f401_systick.py'),
      ('owned-library-project-attempts.json','check_f401_projects.py')]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def images(value,path=''):
    result={}
    if isinstance(value,dict):
        for key,item in value.items():
            if key in ('binSha256','imageSha256','nativeBinSha256'):result[path+'/'+key]=item
            else:result.update(images(item,path+'/'+key))
    elif isinstance(value,list):
        for i,item in enumerate(value):result.update(images(item,path+'/'+str(i)))
    return result
def main():
    baseline=json.loads((ROOT/'reports/interrupt-regressions.json').read_bytes())
    assert baseline['status']=='passed','Finish the sequential primary regressions first'
    for row in baseline['jobs']:
        assert sha(ROOT/'reports'/row['report'])==row['reportSha256'],('Primary report changed',row['report'])
    tracked=['tests/refresh_record_constant_regressions.py','compat/record_constants.py','compat/records.py','compat/strings.py','compat/frontend.py','apc.py']
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareAccessed':False,'baselineCommit':BASE,
        'scope':'Fresh builds/execution of string/record/core probes; compare full image hashes. Previous physical IRQ/NVIC results are revalidated only by identical new builds, never rerun here.',
        'sourceHashes':{p:sha(ROOT/p) for p in tracked},
        'primaryRegressionSha256':sha(ROOT/'reports/interrupt-regressions.json'),'jobs':[]}
    output=ROOT/'reports/record-constant-regressions.json';folder=ROOT/'build/record-constant-tests/regression-logs';folder.mkdir(parents=True,exist_ok=True)
    def run(script):
        with (folder/(script+'.log')).open('wb') as log:
            done=subprocess.run([sys.executable,str(ROOT/'tests'/script)],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        if done.returncode:
            print((folder/(script+'.log')).read_text(encoding='utf-8',errors='replace')[-6000:]);raise RuntimeError(script+' failed')
    def check(name,script):
        path=ROOT/'reports'/name;path.write_bytes(path.read_bytes().replace(b'\r\n',b'\n'))
        data=json.loads(path.read_bytes());assert data['status']!='failed' and data['status']!='running'
        for p,digest in data.get('sourceHashes',{}).items():assert sha(ROOT/p)==digest,(name,'stale source',p)
        before=json.loads(subprocess.check_output(['git','show',BASE+':reports/'+name],cwd=ROOT))
        a,b=images(before),images(data);assert a==b,(name,'image changed',[(k,a.get(k),b.get(k)) for k in set(a)|set(b) if a.get(k)!=b.get(k)][:8])
        report['jobs'].append({'report':name,'script':script,'reportSha256':sha(path),'baselineImageHashEntriesMatched':len(a),'status':data['status']})
        output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
        print(name,len(a),'baseline image hash entries unchanged',flush=True)
    try:
        for name,script in JOBS:run(script);check(name,script)
        run('revalidate_hardware_images.py')
        for name in ('hardware-f401-interrupt-tests.json','hardware-f401-nvic-tests.json'):check(name,'revalidate_hardware_images.py')
        run('verify_ram_scope_regressions.py')
        p=ROOT/'reports/ram-scope-regression-identity.json';p.write_bytes(p.read_bytes().replace(b'\r\n',b'\n'))
        report['summary']={'reports':len(report['jobs']),'baselineImageHashEntriesMatched':sum(r['baselineImageHashEntriesMatched'] for r in report['jobs'])}
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()
