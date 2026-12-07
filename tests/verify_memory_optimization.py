"""Tie production binaries and measured counters to the tested private variant."""
import hashlib
import json
import subprocess
from compare_memory_speed import ROOT,WORK,measure,SIZES,native,TARGETS


def main():
    variants_path=ROOT/'reports/memory-variants.json'
    speed_path=ROOT/'reports/memory-speed.json'
    variants=json.loads(variants_path.read_text());speed=json.loads(speed_path.read_text())
    assert variants['status']==speed['status']=='passed'
    old=subprocess.check_output(['git','show',variants['baseCommit']+':reports/memory-speed.json'],cwd=ROOT)
    assert hashlib.sha256(old).hexdigest()==variants['baselineSha256']
    selected='wide-repeat';runtime=ROOT/'compat/runtime/MikroCompat.pas'
    assert native.sizes.sha(runtime)==variants['runtimeSha256'][selected]==speed['runtimeSha256']
    assert variants['probeSha256']==speed['probeSha256']==native.sizes.sha(ROOT/'tests/fixtures/MemoryCountProbe.mpas')
    report={'status':'running','hardwareTested':False,'variant':selected,
            'runtimeSha256':native.sizes.sha(runtime),'variantsSha256':native.sizes.sha(variants_path),
            'speedSha256':native.sizes.sha(speed_path),'targets':{}}
    try:
        for target in TARGETS.values():
            for profile in ['debug','release']:
                previous=variants['targets'][target.name][selected][profile]
                current=speed['targets'][target.name][profile]
                image=WORK/target.name/profile/'MemoryCountProbe.bin'
                assert native.sizes.sha(image)==previous['binSha256']==current['binSha256']
                assert current['totals']==previous['totals']
                # Execute the installed-path image again with one unaligned case per length.
                checks=[measure(image.parent,target,n,3,1) for n in SIZES]
                for case in checks:
                    recorded=next(c for c in current['cases'] if (c['count'],c['sourceOffset'],c['destinationOffset'])==(case['count'],3,1))
                    assert case==recorded
                report['targets'][target.name+'-'+profile]={'identicalToVerifiedVariant':True,
                    'binSha256':current['binSha256'],'sampledCases':checks}
                print(target.name,profile,'production matches tested variant and measured counters',flush=True)
        for name in ['memory-copy-tests.json','memory-count-tests.json']:
            data=json.loads((ROOT/'reports'/name).read_text())
            assert data['status']=='passed' and data['runtimeSha256']==report['runtimeSha256']
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/memory-production.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
