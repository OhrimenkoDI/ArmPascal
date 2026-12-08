"""Opt-in stacked-argument and long-frame control probes on the authorized F401."""
import argparse,json
from datetime import datetime,timezone
import f401_flash_runner as flash
import run_thumb_stack as sw
ROOT=flash.ROOT
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    path=ROOT/'reports/thumb-stack-tests.json';verified=json.loads(path.read_bytes());assert verified['status']=='passed'
    assert verified['fpcSha256']==flash.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
    for p,h in verified['sourceHashes'].items():assert flash.sha(ROOT/p)==h,p
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'fpcSha256':verified['fpcSha256'],'softwareReportSha256':flash.sha(path),'sourceHashes':dict(verified['sourceHashes']),
      'scope':'F401 Thumb2 control tests. Physical M0+/Thumb1 correction is not tested: only G030 emulator evidence exists. No GPIO or peripheral control.','cases':[]}
    for p in ('tests/run_hardware_f401_thumb_stack.py','tests/f401_flash_runner.py','tests/f401_ram_runner.py'):report['sourceHashes'][p]=flash.sha(ROOT/p)
    output=ROOT/'reports'/('hardware-f401-thumb-stack-tests.json' if args.execute else 'hardware-f401-thumb-stack-builds.json')
    try:
        for known in verified['images']:
            if known['target']!='STM32F401CC':continue
            name=known['probe'];profile=known['profile'];out=sw.WORK/'STM32F401CC'/name/profile;image=out/(name+'.bin')
            assert flash.sha(image)==known['imageSha256']
            expected=[0x12345678,17,32,99] if name=='ThumbIndexProbe' else [0,0x31415926,0x27182818]
            assert known['actual']==known['expected']==expected
            source=ROOT/'tests/fixtures'/(name+'.mpas') if name in ('ThumbStackABIProbe','ThumbIndexProbe') else sw.WORK/'input'/(name+'.mpas')
            assert flash.sha(source)==known['sourceSha256']
            symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
            addresses=[v for k,v in symbols.items() if k.endswith('_$$_RESULTS')];assert len(addresses)==1
            oracle=[*known['expected'],sw.MARKER];flash.validate(image,symbols,addresses[0],len(oracle))
            row={'probe':name,'profile':profile,'imageSha256':flash.sha(image),'hardwareTested':False,'expected':known['expected']}
            report['cases'].append(row)
            if args.execute:
                actual,metadata=flash.run(image,symbols,addresses[0],len(oracle),out/'hardware')
                row.update(hardware=metadata,actual=actual[:-1],completionMarker=actual[-1],hardwareTested=True)
                report['hardwareTested']=True;assert actual==oracle,(name,profile,actual,oracle)
            print(name,profile,'physical pass' if args.execute else 'validated; no hardware access',flush=True)
        assert len(report['cases'])==20
        report['summary']={'images':20,'checkedValues':62 if args.execute else 0}
        report['status']='passed on physical F401' if args.execute else 'validated builds; hardware not accessed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
