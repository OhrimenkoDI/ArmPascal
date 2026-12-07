"""Opt-in SETUP decoding/planning computations; no USB peripheral access."""
import argparse,json
from datetime import datetime,timezone
import f401_flash_runner as flash
import run_usb_setup as software
ROOT=flash.ROOT

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    path=ROOT/'reports/usb-setup-tests.json';verified=json.loads(path.read_bytes())
    assert verified['status']=='passed' and verified['summary']['images']==396
    assert verified['fpcSha256']==flash.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
    for p,digest in verified['sourceHashes'].items():assert flash.sha(ROOT/p)==digest,p
    rows=software.batches()[0];source,expected=software.prepare(0,rows)
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'fpcSha256':verified['fpcSha256'],'softwareReportSha256':flash.sha(path),
        'sourceHashes':dict(verified['sourceHashes']),
        'scope':'RAM computations on 64 synthetic SETUP requests; no OTG registers, pins, USB connection, EP0 transport or enumeration.', 'cases':[]}
    for p in ('tests/run_hardware_f401_usb_setup.py','tests/f401_flash_runner.py','tests/f401_ram_runner.py'):report['sourceHashes'][p]=flash.sha(ROOT/p)
    output=ROOT/'reports'/('hardware-f401-usb-setup-tests.json' if args.execute else 'hardware-f401-usb-setup-builds.json')
    try:
        for profile in ('debug','release'):
            known=next(r for r in verified['images'] if r['target']=='STM32F401CC' and r['batch']==0 and r['profile']==profile)
            out=software.WORK/'STM32F401CC/batch-000'/profile;image=out/(source.stem+'.bin')
            assert flash.sha(image)==known['imageSha256'] and flash.sha(source)==known['sourceSha256']
            assert software.digest(expected)==known['expectedSha256'] and software.digest(rows)==known['caseDataSha256']
            symbols={p[2]:int(p[0],16) for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
            addresses=[v for k,v in symbols.items() if k.endswith('_$$_RESULTS')];assert len(addresses)==1
            oracle=[*expected,software.MARKER];flash.validate(image,symbols,addresses[0],len(oracle))
            row={'profile':profile,'imageSha256':flash.sha(image),'sourceSha256':flash.sha(source),'hardwareTested':False,
                'flashBytes':known['flashBytes'],'staticRamBytes':known['staticRamBytes'],'expected':expected}
            report['cases'].append(row)
            if args.execute:
                actual,metadata=flash.run(image,symbols,addresses[0],len(oracle),out/'hardware')
                row.update(hardware=metadata,actual=actual[:-1],completionMarker=actual[-1],hardwareTested=True)
                report['hardwareTested']=True
                assert actual==oracle,(profile,[(i,a,b) for i,(a,b) in enumerate(zip(actual,oracle)) if a!=b][:12])
            print(profile,len(expected),'values '+('passed on physical F401' if args.execute else 'validated; hardware not accessed'),flush=True)
        report['summary']={'images':2,'casesPerImage':len(rows),'checkedValues':len(expected)*2 if args.execute else 0}
        report['status']='passed on physical F401' if args.execute else 'validated builds; hardware not accessed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
