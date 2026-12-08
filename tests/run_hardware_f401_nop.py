"""Opt-in pure NOP computations on the authorized F401; no GPIO/MMIO."""
from datetime import datetime,timezone
import argparse,json
import f401_flash_runner as flash
import run_nop as sw
ROOT=flash.ROOT

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    source_report=ROOT/'reports/nop-tests.json';verified=json.loads(source_report.read_bytes())
    assert verified['status']=='passed' and verified['summary']=={'images':24,'checkedValues':48,'checkedNops':240}
    assert verified['expected']==sw.EXPECTED
    assert verified['compilerSha256']==flash.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
    for collection in ('sourceHashes','inputHashes'):
        for p,h in verified[collection].items():assert flash.sha(ROOT/p)==h,p
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'softwareReportSha256':flash.sha(source_report),'sourceHashes':dict(verified['sourceHashes']),
      'compilerSha256':verified['compilerSha256'],
      'scope':'Four verified computational F401CC images: NOP statements, loops and calls; output counter and canary checked. Hardware does not single-step each NOP or measure cycles. No GPIO, peripheral registers, DMA, USB or external mechanisms.','cases':[]}
    for p in ('tests/run_hardware_f401_nop.py','tests/f401_flash_runner.py','tests/f401_ram_runner.py'):report['sourceHashes'][p]=flash.sha(ROOT/p)
    output=ROOT/'reports'/('hardware-f401-nop-tests.json' if args.execute else 'hardware-f401-nop-builds.json')
    try:
        for known in verified['images']:
            if known['target']!='STM32F401CC':continue
            name,profile=known['probe'],known['profile'];out=sw.WORK/'STM32F401CC'/name/profile;image=out/(name+'.bin')
            assert known['values']==sw.EXPECTED and flash.sha(image)==known['imageSha256']
            symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
            addresses=[v for k,v in symbols.items() if k.endswith('_$$_RESULTS')];assert len(addresses)==1
            oracle=[*sw.EXPECTED,sw.MARKER];flash.validate(image,symbols,addresses[0],len(oracle))
            row={'probe':name,'profile':profile,'imageSha256':flash.sha(image),'expected':sw.EXPECTED,'hardwareTested':False}
            report['cases'].append(row)
            if args.execute:
                actual,metadata=flash.run(image,symbols,addresses[0],len(oracle),out/'hardware')
                row.update(actual=actual[:-1],completionMarker=actual[-1],hardware=metadata,hardwareTested=True)
                report['hardwareTested']=True;assert actual==oracle,(name,profile,actual)
            print(name,profile,'physical pass' if args.execute else 'validated; no hardware access',flush=True)
        assert len(report['cases'])==4
        report['summary']={'images':4,'checkedValues':8 if args.execute else 0}
        report['status']='passed on physical F401' if args.execute else 'validated builds; hardware not accessed'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()
