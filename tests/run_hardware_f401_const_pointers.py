"""Opt-in execution of reviewed readonly compute/data probes on the authorized F401."""
import argparse,json
from datetime import datetime,timezone
import f401_flash_runner as flash
from run_const_pointers import WORK,inputs,legacy_prepare,MARKER
from run_nvic import sha

ROOT=flash.ROOT
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    software_path=ROOT/'reports/const-pointer-tests.json';software=json.loads(software_path.read_bytes())
    assert software['status']=='passed' and software['summary']['images']==36
    for path,digest in software['sourceHashes'].items():assert sha(ROOT/path)==digest,('stale software verification',path)
    tracked=['tests/run_hardware_f401_const_pointers.py','tests/f401_flash_runner.py','tests/f401_ram_runner.py']
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'softwareReportSha256':sha(software_path),'sourceHashes':dict(software['sourceHashes']),
        'scope':'Only validated readonly pointer computation and unchanged USBdsc address setup/data reads; no USB peripheral, GPIO, DMA or negative Flash writes.',
        'cases':[]}
    report['sourceHashes'].update({p:sha(ROOT/p) for p in tracked})
    output=ROOT/'reports'/('hardware-f401-const-pointer-tests.json' if args.execute else 'hardware-f401-const-pointer-builds.json')
    try:
        for form in ('program','unit','legacy'):
            if form=='legacy':source,spec,expected,count=legacy_prepare();marker=0x600D008D
            else:source,units,expected,count=inputs(form);marker=MARKER
            for profile in ('debug','release'):
                verified=software['legacy']['STM32F401CC'][profile] if form=='legacy' else software['targets']['STM32F401CC'][form][profile]
                out=WORK/'STM32F401CC'/form/profile;image=out/(source.stem+'.bin')
                assert sha(image)==verified['binSha256']
                symbols={p[2]:int(p[0],16) for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
                def address(name):
                    matches=[v for k,v in symbols.items() if k.endswith('_$$_'+name.upper())]
                    assert len(matches)==1,(name,matches)
                    return matches[0]
                if form=='legacy':locations=[address(n) for n in [*spec,'USB_config_dsc_ptr','USB_string_dsc_ptr']]
                else:locations=[address(n) for n in ('FlashBytes','Table','RamData')]
                oracle=[*expected,*locations,marker];assert len(oracle)==count+1
                flash.validate(image,symbols,address('Results'),len(oracle))
                row={'form':form,'profile':profile,'imageSha256':sha(image),'sourceSha256':sha(source),'flashBytes':verified['flashBytes'],'staticRamBytes':verified['staticRamBytes'],
                    'hardwareTested':False,'expected':oracle[:-1],'expectedCompletion':marker}
                report['cases'].append(row)
                if args.execute:
                    report['hardwareAttempted']=True
                    actual,metadata=flash.run(image,symbols,address('Results'),len(oracle),out/'hardware')
                    assert actual==oracle,(form,profile,[(i,a,b) for i,(a,b) in enumerate(zip(actual,oracle)) if a!=b][:15])
                    row.update(hardwareTested=True,hardware=metadata,actual=actual[:-1],completionMarker=actual[-1])
                    report['hardwareTested']=True
                print(form,profile,count,'values '+('passed on physical F401' if args.execute else 'validated in existing image; no hardware access'),flush=True)
        report['summary']={'images':6,'checkedValues':sum(len(r['expected']) for r in report['cases']) if args.execute else 0,'plannedValues':sum(len(r['expected']) for r in report['cases'])}
        report['status']='passed on physical F401' if args.execute else 'validated builds; hardware not accessed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
