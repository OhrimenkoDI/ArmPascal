"""Rebuild two prior physical probes without hardware; retain provenance on identical BINs."""
import json,subprocess,sys
from datetime import datetime,timezone
from pathlib import Path
from refresh_interrupt_regressions import declared_hashes,sha

ROOT=Path(__file__).resolve().parents[1]
JOBS=[('hardware-f401-interrupt-tests.json','run_hardware_f401_interrupts.py'),('hardware-f401-nvic-tests.json','run_hardware_f401_nvic.py')]

def main():
    folder=ROOT/'build/hardware-image-revalidation';folder.mkdir(parents=True,exist_ok=True)
    for name,script in JOBS:
        path=ROOT/'reports'/name;raw=path.read_bytes();previous=json.loads(raw)
        assert previous['hardwareTested'] and previous['status'].startswith('passed')
        (folder/(name+'.physical-before.json')).write_bytes(raw)
        # Builders write their ordinary report. Restore the exact physical report
        # even on failure, then publish only after all image/evidence checks pass.
        try:
            with (folder/(name+'.log')).open('wb') as log:
                process=subprocess.run([sys.executable,str(ROOT/'tests'/script)],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            built_raw=path.read_bytes();built=json.loads(built_raw)
            (folder/(name+'.build-only.json')).write_bytes(built_raw)
            assert process.returncode==0,(script,'build failed')
        finally:path.write_bytes(raw)
        assert not built['hardwareTested'] and not built.get('hardwareAttempted',False)
        assert len(built['cases'])==len(previous['cases'])==2
        for a,b in zip(previous['cases'],built['cases']):
            assert a['hardwareTested'] and not b['hardwareTested']
            for key in ('profile','imageSha256','expected','bindings','flashBytes','staticRamBytes','sourceSha256'):
                assert a[key]==b[key],(name,key)
            assert a['hardware']['imageSha256']==b['imageSha256']
            assert a['actual']==b['expected']
        assert all(sha(ROOT/p)==h for p,h in declared_hashes(built).items())
        previous.setdefault('hardwareRunSourceHashes',dict(previous['sourceHashes']))
        previous['sourceHashes']=built['sourceHashes']
        previous['sourceHashes']['tests/revalidate_hardware_images.py']=sha(Path(__file__))
        previous['buildRevalidation']={'createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareAccessed':False,
            'previousPhysicalReportSha256':__import__('hashlib').sha256(raw).hexdigest(),'buildOnlyReportSha256':__import__('hashlib').sha256(built_raw).hexdigest(),
            'scope':'Fresh compilation produced the same complete BINs, expected results and bindings as the prior real hardware run. Hardware was NOT rerun. Original run source hashes retained separately.',
            'identicalImages':[row['imageSha256'] for row in built['cases']]}
        path.write_bytes((json.dumps(previous,indent=2)+'\n').encode())
        print(name,'2 complete BINs identical; historical physical result retained, no hardware access',flush=True)

if __name__=='__main__':main()
