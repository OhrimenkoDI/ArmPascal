"""Audit final measured ARM/native images and counters, without hardware access."""
from pathlib import Path
from datetime import datetime,timezone
import json,hashlib,subprocess
ROOT=Path(__file__).resolve().parents[1]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    base='f687789';reports={}
    for name in ('target-comparison.json','native-optimization.json'):
        reports[name]=json.loads((ROOT/'reports'/name).read_bytes());assert reports[name]['status']=='passed'
    target=reports['target-comparison.json'];native=reports['native-optimization.json']
    assert native['baselineReportSha256']==sha(ROOT/'reports/target-comparison.json')
    assert target['fpcSha256']==sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
    for report in reports.values():
        assert report['sourceSha256']==sha(ROOT/'tests/fixtures/SpeedProbe.mpas')
        assert report['unitSha256']==sha(ROOT/'tests/fixtures/legacy/uCRC32.mpas')
    rows=[]
    for filename,report in reports.items():
        previous=json.loads(subprocess.check_output(['git','show',base+':reports/'+filename],cwd=ROOT))
        for name,value in report['targets'].items():
            variants=value['builds'] if filename=='target-comparison.json' else value['nativeProfiles']
            old=previous['targets'][name]['builds' if filename=='target-comparison.json' else 'nativeProfiles']
            for profile,item in variants.items():
                assert item['sha256']==old[profile]['sha256'] and item['datasets']==old[profile]['datasets'],(name,profile,'measurement changed')
                folder=ROOT/'build/target-comparison'/name/profile if filename=='target-comparison.json' else ROOT/'build/native-optimization/variants'/profile/name/'mikroPascal'
                assert sha(folder/'SpeedProbe.bin')==item['sha256'],str(folder)
                rows.append({'report':filename,'target':name,'profile':profile,'imageSha256':item['sha256'],'datasets':len(item['datasets']),'sameAsBaseline':True})
    assert len(rows)==66 and len(target['targets'])==6 and not native['failedConfigurations']
    tracked=['tests/verify_closing_comparison.py','tests/compare_targets.py','tests/compare_native_optimization.py','tests/compare_speed.py','tests/compare_sizes.py','tests/arm_emulator.py','tests/emulator_version.py','apc.py']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    output={'status':'passed','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareAccessed':False,'baselineCommit':base,
      'sourceHashes':{p:sha(ROOT/p) for p in tracked},'reportHashes':{p:sha(ROOT/'reports'/p) for p in reports},'images':rows,
      'summary':{'targetBuilds':18,'nativeOptimizationBuilds':48,'datasetsPerBuild':3,'unchangedMeasuredBuilds':66},
      'scope':'Fresh CRC/HEX builds and execution under current frontend. Instruction/access counts are not hardware cycles/time. Previous full regression graph remains historical.'}
    (ROOT/'reports/closing-comparison-audit.json').write_bytes((json.dumps(output,indent=2)+'\n').encode());print(output['summary'])
if __name__=='__main__':main()
