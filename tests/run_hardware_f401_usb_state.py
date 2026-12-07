"""Opt-in pure USB protocol-state calculations on F401; no USB peripheral access."""
import argparse,json
from datetime import datetime,timezone
import f401_flash_runner as flash
from run_usb_device_state import WORK,prepare,MARKER,sha

ROOT=flash.ROOT
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    software_path=ROOT/'reports/usb-device-state-tests.json';software=json.loads(software_path.read_bytes())
    assert software['status']=='passed' and software['summary']['images']==12
    for path,digest in software['sourceHashes'].items():assert sha(ROOT/path)==digest,('stale software verification',path)
    source,rows,expected=prepare();assert sha(source)==software['sourceSha256'] and expected==software['expected']
    tracked=['tests/run_hardware_f401_usb_state.py','tests/f401_flash_runner.py','tests/f401_ram_runner.py']
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'softwareReportSha256':sha(software_path),'sourceHashes':dict(software['sourceHashes']),
        'scope':'Pure owned state transitions in RAM after synthetic confirmed events. No USB registers, clock/pins, endpoint or host enumeration; not a USB device hardware test.',
        'cases':[]}
    report['sourceHashes'].update({p:sha(ROOT/p) for p in tracked})
    output=ROOT/'reports'/('hardware-f401-usb-state-tests.json' if args.execute else 'hardware-f401-usb-state-builds.json')
    try:
        for profile in ('debug','release'):
            verified=software['targets']['STM32F401CC'][profile]
            out=WORK/'STM32F401CC'/profile;image=out/(source.stem+'.bin')
            assert sha(image)==verified['imageSha256']
            symbols={p[2]:int(p[0],16) for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
            addresses=[v for k,v in symbols.items() if k.endswith('_$$_RESULTS')];assert len(addresses)==1
            oracle=[*expected,MARKER];flash.validate(image,symbols,addresses[0],len(oracle))
            row={'profile':profile,'imageSha256':sha(image),'sourceSha256':sha(source),'flashBytes':verified['flashBytes'],'staticRamBytes':verified['staticRamBytes'],
                'hardwareTested':False,'expected':expected,'expectedCompletion':MARKER}
            report['cases'].append(row)
            if args.execute:
                report['hardwareAttempted']=True
                actual,metadata=flash.run(image,symbols,addresses[0],len(oracle),out/'hardware')
                assert actual==oracle,(profile,[(i,a,b) for i,(a,b) in enumerate(zip(actual,oracle)) if a!=b][:15])
                row.update(hardwareTested=True,hardware=metadata,actual=actual[:-1],completionMarker=actual[-1])
                report['hardwareTested']=True
            print(profile,len(expected),'state values '+('passed on physical F401' if args.execute else 'validated in existing image; no hardware access'),flush=True)
        report['summary']={'images':2,'transitionsPerImage':len(rows),'checkedValues':len(expected)*2 if args.execute else 0,'plannedValues':len(expected)*2}
        report['status']='passed on physical F401' if args.execute else 'validated builds; hardware not accessed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
