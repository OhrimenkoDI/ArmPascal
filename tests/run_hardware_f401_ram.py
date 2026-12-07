"""Run already verified scope kernels on the authorized F401, strictly in RAM."""
import argparse,json,struct
from datetime import datetime,timezone
import f401_ram_runner as ram
import run_ram_scopes as scopes
import investigate_ram_scopes as investigation

ROOT=ram.ROOT;WORK=ROOT/'build/hardware-f401-ram'


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--execute',action='store_true',help='Use the explicitly authorized physical F401; RAM only, no Flash programming')
    parser.add_argument('--quick',action='store_true',help='One Word/local Release case for bring-up')
    args=parser.parse_args()
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),
        'hardwareTested':False,'flashWritten':False,'targetIdentity':'Device ID0x423, Flash256KiB, package not determined',
        'compiledProfile':'STM32F401CC core/memory profile; no package pin assumptions',
        'scope':'RAM-linked production frontend kernels. Local/value/VAR low/high/sign bits, shadowing, canaries and recursive frames. No GPIO/peripheral driver, IRQ or timing claim.',
        'sourceHashes':{p:ram.sha(ROOT/p) for p in ['tests/run_hardware_f401_ram.py','tests/f401_ram_runner.py',
            'tests/run_ram_scopes.py','tests/investigate_ram_scopes.py','compat/ram_scopes.py','compat/sbits.py','compat/armbuild.py','apc.py']},
        'fpcSha256':ram.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'cases':[]}
    output=ROOT/'reports'/('hardware-f401-ram-bringup.json' if args.quick else 'hardware-f401-ram-tests.json')
    jobs=[]
    if args.quick:
        sources,expected=scopes.prepare('word','local')
        jobs.append(('word-local','release',sources['program'],[],expected))
    else:
        for kind in investigation.KINDS:
            for storage in ('local','value','var'):
                sources,expected=scopes.prepare(kind,storage)
                for profile in ('debug','release'):
                    jobs.append((kind+'-'+storage,profile,sources['program'],[],expected))
        sources,expected=scopes.prepare('word','var')
        for profile in ('debug','release'):
            jobs.append(('unit-word-var',profile,sources['unit-main'],[sources['unit']],expected))
        source,expected=scopes.recursive_source()
        for profile in ('debug','release'):jobs.append(('recursive',profile,source,[],expected))
    try:
        for index,(case,profile,source,units,expected) in enumerate(jobs):
            out=WORK/case/profile
            image,symbols,built=ram.build(source,units,out,profile)
            results=[v for k,v in symbols.items() if k.endswith('_$$_RESULTS')]
            assert len(results)==1
            address=results[0];count=len(expected)+1
            # Re-execute the RAM-linked image before any physical upload.
            values,stats=investigation.observe(out,built,ram.RAM_TARGET,None,True,len(expected))
            assert values==expected and stats['unalignedAccesses']==0
            row={'case':case,'profile':profile,'imageSha256':ram.sha(image),'imageBytes':image.stat().st_size,
                'sourceHashes':{str(p.relative_to(ROOT)):ram.sha(p) for p in [source,*units]},
                'resultAddress':address,'expected':expected,'ramLinkedEmulationPassed':True,
                'emulatorExecution':stats,'hardwareTested':False}
            if args.execute:
                report['hardwareAttempted']=True
                actual,metadata=ram.run(image,symbols,address,count,out/'hardware',flash_check=index in (0,len(jobs)-1))
                assert actual[-1]==investigation.MARKER,('Completion marker missing',case,profile,hex(actual[-1]))
                assert actual[:-1]==expected,(case,profile,[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b][:10])
                row.update(hardwareTested=True,hardware=metadata,actual=actual[:-1],completionMarker=actual[-1])
                report['hardwareTested']=True
            report['cases'].append(row)
            output.write_text(json.dumps(report,indent=2)+'\n')
            print(case,profile,len(expected),'values passed on '+('physical F401 RAM' if args.execute else 'RAM-linked emulator only'),flush=True)
        if args.execute:
            first=report['cases'][0]['hardware']['flashReadback']['beforeSha256']
            last=report['cases'][-1]['hardware']['flashReadback']['afterSha256']
            assert first==last,'Flash changed across the test suite'
            report['flashReadbackAcrossSuite']={'bytes':262144,'sha256':first,'unchanged':True}
        report['summary']={'images':len(jobs),'checkedValues':sum(len(row['expected']) for row in report['cases'])}
        report['status']='passed on physical F401 from RAM' if args.execute else 'passed RAM-linked emulation; hardware not accessed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
