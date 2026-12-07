"""Preserve actual SysTick evidence after an identical, separately built image check."""
import json,hashlib
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    actual=ROOT/'reports/hardware-f401-systick-tests.json'
    build=ROOT/'reports/hardware-f401-systick-builds.json'
    previous_raw=actual.read_bytes();previous=json.loads(previous_raw);fresh=json.loads(build.read_bytes())
    assert previous['status']=='passed on physical F401' and previous['hardwareTested']
    assert fresh['status']=='built; hardware not accessed' and not fresh['hardwareTested'] and not fresh.get('hardwareAttempted')
    for path,digest in fresh['sourceHashes'].items():assert sha(ROOT/path)==digest,path
    assert previous['fpcSha256']==fresh['fpcSha256']==sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
    assert len(previous['cases'])==len(fresh['cases'])==2
    for old,new in zip(previous['cases'],fresh['cases']):
        assert old['hardwareTested'] and not new['hardwareTested']
        for key in ('profile','imageSha256','expected','bindings','flashBytes','staticRamBytes','sourceSha256','runtimeLibraries'):
            assert old[key]==new[key],key
        assert old['actual']==new['expected'] and old['hardware']['imageSha256']==new['imageSha256']
        assert old['hardware']['cfsr']==old['hardware']['hfsr']==0
    folder=ROOT/'build/hardware-image-revalidation';folder.mkdir(parents=True,exist_ok=True)
    (folder/'systick.physical-before.json').write_bytes(previous_raw)
    previous.setdefault('hardwareRunSourceHashes',dict(previous['sourceHashes']))
    previous['sourceHashes']=dict(fresh['sourceHashes'])
    for path in ('tests/revalidate_systick_hardware.py','compat/const_pointers.py'):
        previous['sourceHashes'][path]=sha(ROOT/path)
    previous['buildRevalidation']={'createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareAccessed':False,
        'previousPhysicalReportSha256':hashlib.sha256(previous_raw).hexdigest(),'buildOnlyReportSha256':sha(build),
        'scope':'Both complete BINs, expected results, production bindings and runtime sources match the earlier physical test. This step did NOT access hardware; original hardware-run source hashes and results retained.',
        'identicalImages':[row['imageSha256'] for row in fresh['cases']]}
    actual.write_bytes((json.dumps(previous,indent=2)+'\n').encode())
    print('SysTick: two rebuilt BINs identical; retained actual physical run, no new hardware access',flush=True)

if __name__=='__main__':main()
