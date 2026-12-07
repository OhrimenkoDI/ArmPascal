"""Sequential revalidation for local Char-to-Byte constants; no hardware access."""
import json,subprocess,sys,hashlib
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];BASE='6bb143f'
SCRIPTS=['run_named_byte_constants.py','check_record_constant_projects.py','run_corpus.py',
         'refresh_interrupt_regressions.py','refresh_record_constant_regressions.py','run_record_constants.py']
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def images(value,path=''):
    result={}
    if isinstance(value,dict):
        for key,item in value.items():
            if key in ('binSha256','imageSha256','nativeBinSha256') or key=='sha256' and ('flashBytes' in value or 'flashBinBytes' in value):result[path+'/'+key]=item
            else:result.update(images(item,path+'/'+key))
    elif isinstance(value,list):
        for i,item in enumerate(value):result.update(images(item,path+'/'+str(i)))
    return result

def main():
    tracked=sorted({p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py')}|
        {'apc.py','tests/refresh_named_byte_regressions.py','tests/run_named_byte_constants.py','tests/test_named_byte_constants.py'})
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareAccessed':False,
        'baselineCommit':subprocess.check_output(['git','rev-parse',BASE],cwd=ROOT,text=True).strip(),
        'scope':'Byte/Char matrix, full copy-based project attempts, current software regressions and identical rebuilds of historical physical IRQ/NVIC images. No physical test is repeated.',
        'sourceHashes':{p:sha(ROOT/p) for p in tracked},'completedScripts':[],'reports':[]}
    output=ROOT/'reports/named-byte-regressions.json';folder=ROOT/'build/named-byte-constant-tests/regression-logs';folder.mkdir(parents=True,exist_ok=True)
    def save():output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
    try:
        save()
        for script in SCRIPTS:
            print('Starting',script,flush=True)
            with (folder/(script+'.log')).open('wb') as log:
                result=subprocess.run([sys.executable,str(ROOT/'tests'/script)],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            if result.returncode:
                print((folder/(script+'.log')).read_text(encoding='utf-8',errors='replace')[-6000:]);raise RuntimeError(script+' failed')
            report['completedScripts'].append(script);save();print('Passed',script,flush=True)
        names={'named-byte-constant-tests.json','record-constant-tests.json','record-constant-full-usb-attempt.json','systick-project-attempts.json','corpus-matrix.json','ram-scope-regression-identity.json'}
        for manifest in ('interrupt-regressions.json','record-constant-regressions.json'):
            data=json.loads((ROOT/'reports'/manifest).read_bytes());assert data['status']=='passed'
            names.add(manifest)
            for job in data['jobs']:
                assert sha(ROOT/'reports'/job['report'])==job['reportSha256'],('Manifest input changed',job['report'])
                names.add(job['report'])
        for name in sorted(names):
            path=ROOT/'reports'/name;data=json.loads(path.read_bytes())
            assert data['status'] not in ('running','failed'),(name,data['status'])
            sources=dict(data.get('sourceHashes',{}));sources.update({'compat/'+p:h for p,h in data.get('adapterHashes',{}).items()})
            for p,digest in sources.items():assert sha(ROOT/p)==digest,(name,'stale source',p)
            if 'fpcSha256' in data:assert data['fpcSha256']==sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
            before=subprocess.run(['git','show',BASE+':reports/'+name],cwd=ROOT,capture_output=True)
            matched=None
            if not before.returncode:
                a,b=images(json.loads(before.stdout)),images(data)
                assert a==b,(name,'image changed',[(k,a.get(k),b.get(k)) for k in set(a)|set(b) if a.get(k)!=b.get(k)][:8])
                matched=len(a)
            report['reports'].append({'report':name,'reportSha256':sha(path),'baselineImageHashEntriesMatched':matched,'status':data['status']})
        assert all(sha(ROOT/p)==h for p,h in report['sourceHashes'].items()),'Sources changed during tests'
        report['summary']={'reports':len(report['reports']),'baselineImageHashEntriesMatched':sum(r['baselineImageHashEntriesMatched'] or 0 for r in report['reports'])}
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:save()

if __name__=='__main__':main()
