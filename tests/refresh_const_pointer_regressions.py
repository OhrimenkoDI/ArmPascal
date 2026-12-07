"""Sequential current regression manifest after readonly pointers; no hardware runs."""
import json,subprocess,sys,hashlib
from datetime import datetime,timezone
from pathlib import Path
from refresh_named_byte_regressions import images
ROOT=Path(__file__).resolve().parents[1];BASE='8cd2a32'
SCRIPTS=[('run_corpus.py',()),('check_record_constant_projects.py',()),
         ('refresh_interrupt_regressions.py',('--force',)),('refresh_record_constant_regressions.py',()),
         ('run_record_constants.py',()),('run_named_byte_constants.py',()),
         ('run_legacy_usb_descriptors.py',()),('revalidate_systick_hardware.py',())]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    tracked=sorted({p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py')}|
        {'apc.py','compat/runtime/APCConstPointers.pas','tests/refresh_const_pointer_regressions.py',
         'tests/refresh_named_byte_regressions.py','tests/run_const_pointers.py','tests/test_const_pointers.py',
         'tests/run_hardware_f401_const_pointers.py','tests/revalidate_systick_hardware.py'})
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareAccessed':False,
        'baselineCommit':subprocess.check_output(['git','rev-parse',BASE],cwd=ROOT,text=True).strip(),
        'scope':'Current software regression graph and identical rebuilds of historical IRQ/NVIC/SysTick hardware images. The separate readonly physical report is checked, never rerun here. One intentional addition: previously rejected full USBdsc now builds.',
        'sourceHashes':{p:sha(ROOT/p) for p in tracked},'completedScripts':[],'reports':[],'intentionalNewImages':[]}
    output=ROOT/'reports/const-pointer-regressions.json';folder=ROOT/'build/const-pointer-tests/regression-logs';folder.mkdir(parents=True,exist_ok=True)
    def save():output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
    try:
        save()
        for script,args in SCRIPTS:
            print('Starting',script,flush=True)
            with (folder/(script+'.log')).open('wb') as log:
                result=subprocess.run([sys.executable,str(ROOT/'tests'/script),*args],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            if result.returncode:
                print((folder/(script+'.log')).read_text(encoding='utf-8',errors='replace')[-6000:]);raise RuntimeError(script+' failed')
            report['completedScripts'].append(script);save();print('Passed',script,flush=True)
        names={'named-byte-constant-tests.json','record-constant-tests.json','record-constant-full-usb-attempt.json',
            'systick-project-attempts.json','corpus-matrix.json','ram-scope-regression-identity.json',
            'legacy-usb-descriptor-tests.json','const-pointer-tests.json','hardware-f401-const-pointer-tests.json',
            'hardware-f401-systick-tests.json','const-pointer-investigation.json','legacy-usb-table-investigation.json'}
        for manifest in ('interrupt-regressions.json','record-constant-regressions.json'):
            data=json.loads((ROOT/'reports'/manifest).read_bytes());assert data['status']=='passed'
            names.add(manifest)
            for job in data['jobs']:
                assert sha(ROOT/'reports'/job['report'])==job['reportSha256'],('Manifest input changed',job['report'])
                names.add(job['report'])
        physical=json.loads((ROOT/'reports/hardware-f401-const-pointer-tests.json').read_bytes())
        assert physical['status']=='passed on physical F401' and physical['hardwareTested']
        assert physical['softwareReportSha256']==sha(ROOT/'reports/const-pointer-tests.json')
        for name in sorted(names):
            path=ROOT/'reports'/name;data=json.loads(path.read_bytes())
            assert data['status'] not in ('running','failed'),(name,data['status'])
            sources=dict(data.get('sourceHashes',{}));sources.update({'compat/'+p:h for p,h in data.get('adapterHashes',{}).items()})
            for p,digest in sources.items():assert sha(ROOT/p)==digest,(name,'stale source',p)
            if 'fpcSha256' in data:assert data['fpcSha256']==sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
            before=subprocess.run(['git','show',BASE+':reports/'+name],cwd=ROOT,capture_output=True)
            matched=None
            if not before.returncode:
                previous=json.loads(before.stdout);a,b=images(previous),images(data)
                if name=='record-constant-full-usb-attempt.json':
                    assert previous['status']=='rejected' and data['status']=='built only'
                    assert a=={} and set(b)=={'/build/sha256'} and data['build']['target']=='STM32F401CC'
                    assert data['sourceSha256']=='7ce50223a5982d55b822b3e166b2397865ec8e390c43051a0e85067a2c6cb8bd'
                    report['intentionalNewImages'].append({'report':name,'images':b,'reason':'Full unchanged USBdsc now accepted; data/address semantics separately tested on six CPUs and real F401.'})
                else:assert a==b,(name,'existing image changed',[(k,a.get(k),b.get(k)) for k in set(a)|set(b) if a.get(k)!=b.get(k)][:8])
                matched=len(a)
            report['reports'].append({'report':name,'reportSha256':sha(path),'baselineImageHashEntriesMatched':matched,'status':data['status']})
        assert all(sha(ROOT/p)==h for p,h in report['sourceHashes'].items()),'Sources changed during regressions'
        report['summary']={'reports':len(report['reports']),'baselineImageHashEntriesMatched':sum(r['baselineImageHashEntriesMatched'] or 0 for r in report['reports']),'intentionalNewImageReports':len(report['intentionalNewImages'])}
        report['status']='passed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:save()
if __name__=='__main__':main()
