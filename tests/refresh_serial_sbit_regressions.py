"""Fresh sequential regression graph after F401 serial sbit integration."""
import json,subprocess,sys,hashlib,shutil
from datetime import datetime,timezone
from pathlib import Path
from refresh_extraction_regressions import JOBS as PREVIOUS
from refresh_named_byte_regressions import images
ROOT=Path(__file__).resolve().parents[1];BASE='1209108'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
from refresh_thumb_regressions import JOBS as PRIOR_JOBS
JOBS=[('serial-bit-tests.json','run_serial_bits.py',()),('serial-sbit-tests.json','run_serial_sbits.py',()),*PRIOR_JOBS]

def main():
    folder=ROOT/'build/serial-sbit-regressions';folder.mkdir(parents=True,exist_ok=True)
    old_images=folder/'baseline-images';old_images.mkdir(exist_ok=True)
    compiler=sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
    tracked=['tests/run_serial_sbits.py','tests/run_serial_bits.py','libraries/stm32/ArmSerialBitsF401.pas','tests/refresh_serial_sbit_regressions.py','tests/run_thumb_stack.py','fpc-arm/patch_thumb_stack.py','fpc-arm/rebuild_toolchain.py','fpc-arm/fpc-3.2.2-g030.patch','apc.py']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    output=ROOT/'reports/serial-sbit-regressions.json'
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'baselineCommit':BASE,
      'fpcSha256':compiler,'sourceHashes':{p:sha(ROOT/p) for p in tracked},
      'scope':'Fresh compilation/execution after bounded F401 serial sbit integration. USART/DMA are modeled only; physical jobs execute prior verified computational/core tests. No M0+ hardware.',
      'reports':[],'changedImages':[]}
    baseline={}
    for name,_,_ in JOBS:
        result=subprocess.run(['git','show',BASE+':reports/'+name],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        baseline[name]=json.loads(result.stdout) if result.returncode==0 else {}
    hashes={h for data in baseline.values() for h in images(data).values()}
    for p in (ROOT/'build').rglob('*.bin'):
        if old_images in p.parents:continue
        digest=sha(p)
        if digest in hashes and not(old_images/(digest+'.bin')).exists():shutil.copy2(p,old_images/(digest+'.bin'))
    report['baselineImagesPreserved']=len(list(old_images.glob('*.bin')))
    def save():output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
    try:
        for name,script,args in JOBS:
            print('Starting',script,*args,flush=True)
            with (folder/(script+'.log')).open('wb') as log:
                process=subprocess.run([sys.executable,str(ROOT/'tests'/script),*args],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            if process.returncode:
                print((folder/(script+'.log')).read_text(encoding='utf-8',errors='replace')[-6000:]);raise RuntimeError(script+' failed')
            path=ROOT/'reports'/name
            path.write_bytes(path.read_bytes().replace(b'\r\n',b'\n'))
            data=json.loads(path.read_bytes());assert data['status'] not in ('running','failed'),(name,data['status'])
            for key in ('fpcSha256','compilerSha256'):
                if key in data:
                    value=data[key].get('armPascal') if isinstance(data[key],dict) else data[key]
                    assert value==compiler,(name,'compiler mismatch')
            for p,digest in data.get('sourceHashes',{}).items():assert sha(ROOT/p)==digest,(name,'stale source',p)
            before,after=images(baseline[name]),images(data)
            changes=[{'key':k,'before':before.get(k),'after':after.get(k)} for k in sorted(set(before)|set(after)) if before.get(k)!=after.get(k)]
            if changes:report['changedImages'].append({'report':name,'changes':changes})
            report['reports'].append({'report':name,'script':script,'arguments':args,'status':data['status'],'reportSha256':sha(path),
              'matchedImageHashEntries':sum(before.get(k)==v for k,v in after.items()),'changedImageHashEntries':len(changes),'hardwareExecuted':bool(set(args)&{'--execute','--hardware'})})
            save();print('Passed',script,'changed image entries',len(changes),flush=True)
        assert sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')==compiler
        assert all(sha(ROOT/p)==h for p,h in report['sourceHashes'].items())
        assert all(sha(ROOT/'reports'/r['report'])==r['reportSha256'] for r in report['reports'])
        report['summary']={'reports':len(report['reports']),'baselineImageHashEntriesMatched':sum(r['matchedImageHashEntries'] for r in report['reports']),
          'changedImageHashEntries':sum(r['changedImageHashEntries'] for r in report['reports']),'physicalJobs':sum(r['hardwareExecuted'] for r in report['reports'])}
        report['status']='passed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:save()
if __name__=='__main__':main()
