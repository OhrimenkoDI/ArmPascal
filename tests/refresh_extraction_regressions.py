"""Fresh regression graph for the patched compiler; old manifests remain historical."""
import json,subprocess,sys,hashlib
from datetime import datetime,timezone
from pathlib import Path
from refresh_interrupt_regressions import JOBS as PRIMARY
from refresh_record_constant_regressions import JOBS as SECONDARY
from refresh_named_byte_regressions import images
ROOT=Path(__file__).resolve().parents[1];BASE='ac38d0c'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
JOBS=[('corpus-matrix.json','run_corpus.py',()),*PRIMARY,
      *((name,script,()) for name,script in SECONDARY),
      ('record-constant-full-usb-attempt.json','check_record_constant_projects.py',()),
      ('record-constant-tests.json','run_record_constants.py',()),
      ('named-byte-constant-tests.json','run_named_byte_constants.py',()),
      ('legacy-usb-descriptor-tests.json','run_legacy_usb_descriptors.py',()),
      ('const-pointer-tests.json','run_const_pointers.py',()),
      ('usb-device-state-tests.json','run_usb_device_state.py',()),
      ('target-tests.json','run_targets.py',()),
      ('code-size-comparison.json','compare_sizes.py',()),
      ('target-comparison.json','compare_targets.py',()),
      ('native-optimization.json','compare_native_optimization.py',()),
      ('hardware-f401-interrupt-tests.json','run_hardware_f401_interrupts.py',('--execute',)),
      ('hardware-f401-nvic-tests.json','run_hardware_f401_nvic.py',('--execute',)),
      ('hardware-f401-systick-tests.json','run_hardware_f401_systick.py',('--execute',)),
      ('hardware-f401-const-pointer-tests.json','run_hardware_f401_const_pointers.py',('--execute',)),
      ('hardware-f401-usb-state-tests.json','run_hardware_f401_usb_state.py',('--execute',))]

def main():
    folder=ROOT/'build/extraction-regressions';folder.mkdir(parents=True,exist_ok=True)
    compiler=sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
    tracked=['tests/refresh_extraction_regressions.py','tests/run_record_extraction.py','fpc-arm/patch_record_extract.py','fpc-arm/rebuild_toolchain.py','fpc-arm/fpc-3.2.2-g030.patch','apc.py']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    output=ROOT/'reports/extraction-regressions.json'
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'baselineCommit':BASE,
        'fpcSha256':compiler,'sourceHashes':{p:sha(ROOT/p) for p in tracked},
        'scope':'Fresh compilation/execution after ARM optimizer fix. Changed image hashes are listed for review, never treated as identity. Explicit hardware jobs are real F401 executions; other jobs are software only.',
        'reports':[],'changedImages':[]}
    def save():output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
    try:
        for name,script,args in JOBS:
            print('Starting',script,*args,flush=True)
            with (folder/(script+'.log')).open('wb') as log:
                process=subprocess.run([sys.executable,str(ROOT/'tests'/script),*args],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            if process.returncode:
                print((folder/(script+'.log')).read_text(encoding='utf-8',errors='replace')[-6000:]);raise RuntimeError(script+' failed')
            path=ROOT/'reports'/name
            data=json.loads(path.read_bytes());assert data['status'] not in ('running','failed'),(name,data['status'])
            for key in ('fpcSha256','compilerSha256'):
                if key in data:
                    value=data[key].get('armPascal') if isinstance(data[key],dict) else data[key]
                    assert value==compiler,(name,'compiler mismatch')
            for p,digest in data.get('sourceHashes',{}).items():assert sha(ROOT/p)==digest,(name,'stale source',p)
            a=json.loads(subprocess.check_output(['git','show',BASE+':reports/'+name],cwd=ROOT))
            before,after=images(a),images(data)
            changes=[{'key':k,'before':before.get(k),'after':after.get(k)} for k in sorted(set(before)|set(after)) if before.get(k)!=after.get(k)]
            if changes:report['changedImages'].append({'report':name,'changes':changes})
            report['reports'].append({'report':name,'script':script,'arguments':args,'status':data['status'],'reportSha256':sha(path),
                'matchedImageHashEntries':sum(before.get(k)==v for k,v in after.items()),'changedImageHashEntries':len(changes),'hardwareExecuted':'--execute'in args})
            save();print('Passed',script,'changed image entries',len(changes),flush=True)
        assert sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')==compiler
        assert all(sha(ROOT/p)==h for p,h in report['sourceHashes'].items())
        assert all(sha(ROOT/'reports'/r['report'])==r['reportSha256'] for r in report['reports'])
        report['summary']={'reports':len(report['reports']),'baselineImageHashEntriesMatched':sum(r['matchedImageHashEntries'] for r in report['reports']),
            'changedImageHashEntries':sum(r['changedImageHashEntries'] for r in report['reports']),
            'physicalJobs':sum(r['hardwareExecuted'] for r in report['reports'])}
        report['status']='passed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:save()
if __name__=='__main__':main()
