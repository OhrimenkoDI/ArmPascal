"""Opt-in descriptor payload computations on the authorized F401; no USB MMIO."""
import argparse,json
from datetime import datetime,timezone
import f401_flash_runner as flash
import run_usb_standard_control as software
ROOT=flash.ROOT

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    path=ROOT/'reports/usb-standard-control-tests.json';verified=json.loads(path.read_bytes());groups=software.batches()
    assert verified['status']=='passed' and verified['summary']['images']==len(groups)*12
    assert verified['fpcSha256']==flash.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
    for collection in ('sourceHashes','legacyHashes'):
        for p,digest in verified[collection].items():assert flash.sha(ROOT/p)==digest,p
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'fpcSha256':verified['fpcSha256'],'softwareReportSha256':flash.sha(path),'sourceHashes':dict(verified['sourceHashes']),'legacyHashes':verified['legacyHashes'],
      'scope':'Device-standard control requests, persistent replies, deferred address and explicit simulated class outcomes. No class implementation, OTG registers, pins, USB wire protocol or application execution.', 'cases':[]}
    for p in ('tests/run_hardware_f401_usb_standard_control.py','tests/f401_flash_runner.py','tests/f401_ram_runner.py'):report['sourceHashes'][p]=flash.sha(ROOT/p)
    output=ROOT/'reports'/('hardware-f401-usb-standard-control-tests.json' if args.execute else 'hardware-f401-usb-standard-control-builds.json')
    try:
        for index,rows in enumerate(groups):
            source,expected=software.prepare(index,rows)
            for profile in ('debug','release'):
                known=next(r for r in verified['images'] if r['target']=='STM32F401CC' and r['batch']==index and r['profile']==profile)
                out=software.WORK/'STM32F401CC'/f'batch-{index:03d}'/profile;image=out/(source.stem+'.bin')
                assert flash.sha(image)==known['imageSha256'] and flash.sha(source)==known['sourceSha256']
                assert software.digest(expected)==known['expectedSha256'] and software.digest(rows)==known['caseDataSha256']
                symbols={p[2]:int(p[0],16) for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
                addresses=[v for k,v in symbols.items() if k.endswith('_$$_RESULTS')];assert len(addresses)==1
                oracle=[*expected,software.MARKER];flash.validate(image,symbols,addresses[0],len(oracle))
                row={'batch':index,'profile':profile,'imageSha256':flash.sha(image),'sourceSha256':flash.sha(source),'hardwareTested':False,
                  'flashBytes':known['flashBytes'],'staticRamBytes':known['staticRamBytes'],'expected':expected}
                report['cases'].append(row)
                if args.execute:
                    actual,metadata=flash.run(image,symbols,addresses[0],len(oracle),out/'hardware')
                    row.update(hardware=metadata,actual=actual[:-1],completionMarker=actual[-1],hardwareTested=True)
                    report['hardwareTested']=True
                    assert actual==oracle,(index,profile,[(i,a,b) for i,(a,b) in enumerate(zip(actual,oracle)) if a!=b][:16])
                print(index,profile,len(expected),'values '+('passed on physical F401' if args.execute else 'validated; hardware not accessed'),flush=True)
        report['summary']={'images':len(report['cases']),'casesPerProfile':len(software.scenarios()),
          'checkedValues':sum(len(r['expected']) for r in report['cases']) if args.execute else 0}
        report['status']='passed on physical F401' if args.execute else 'validated builds; hardware not accessed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
