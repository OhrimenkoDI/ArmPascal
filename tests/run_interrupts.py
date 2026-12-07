"""Actual frontend IV/ICS_AUTO, production startup, modeled exception observer."""
import json
from datetime import datetime,timezone
import apc
from compat.targets import get_target
from compat.interrupts import vector_table
import investigate_f401_isr as probe
from emulator_version import engine_info

ROOT=apc.ROOT;WORK=ROOT/'build/interrupt-tests'


def main():
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'productionFrontend':True,'productionStartup':True,
        'scope':'Real frontend IV/ICS_AUTO exports and production wrappers. Observer explicitly models entry/unstacking; not physical NVIC delivery.',
        'emulator':engine_info(),'sourceHashes':{p:probe.sha(ROOT/p) for p in [
            'tests/run_interrupts.py','tests/investigate_f401_isr.py','compat/interrupts.py',
            'compat/data/f401-vectors.json','compat/frontend.py','compat/armbuild.py','apc.py']},
        'fpcSha256':probe.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'targets':{},'negativeControls':{}}
    output=ROOT/'reports/interrupt-tests.json'
    try:
        probe.WORK=WORK/'inputs'
        for name in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            target=get_target(name);slots,reference=probe.source_slots(target)
            assert [r['stHandler'] for r in vector_table(name)]==slots[2:]
            row=report['targets'][name]={'stStartup':reference,'builds':{}}
            for unit in (False,True):
                source,units=probe.inputs(False,unit)
                for profile in ('debug','release'):
                    label=('unit-' if unit else '')+profile;out=WORK/name/label
                    built=apc.build(source,units,out,profile,target=name)
                    data={'imageSha256':built['sha256'],'flashBytes':built['flashBytes'],
                          'staticRamBytes':built['staticRamBytes'],'bindings':built['interruptBindings'],
                          'inputHashes':{str(p.relative_to(ROOT)):probe.sha(p) for p in [source,*units]},'cases':[]}
                    assert sorted(b['vectorIndex'] for b in built['interruptBindings'])==[15,44,45]
                    row['builds'][label]=data
                    for seed in (0,1,7,65535):
                        for psp in (False,True):
                            for offset,align in ((0,True),(4,True),(4,False)):
                                for vector,nested in ((44,False),(44,True),(15,False)):
                                    data['cases'].append(probe.observe(out,built,target,None,True,seed,vector,psp,offset,align,nested))
                    if name=='STM32F401CC' and label=='release':
                        for mutation,message in {'callee-register':'Callee registers damaged','hardware-frame':'Hardware frame damaged',
                            'stack-pointer':'Handler MSP not restored','exc-return':'Invalid EXC_RETURN'}.items():
                            try:probe.observe(out,built,target,None,True,7,44,False,4,True,True,mutation)
                            except AssertionError as exc:
                                assert message in str(exc);report['negativeControls'][mutation]=str(exc)
                            else:raise AssertionError('Corrupt ISR state accepted')
                    print(name,label,len(data['cases']),'production ISR contexts passed',flush=True)
                    output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
        cases=[c for t in report['targets'].values() for b in t['builds'].values() for c in b['cases']]
        report['summary']={'images':12,'contexts':len(cases),'nestedContexts':sum(c['execution']['nested'] for c in cases),
                           'handlerReturns':sum(len(c['execution']['returns']) for c in cases),
                           'independentValues':sum(len(c['values']) for c in cases),'negativeControls':len(report['negativeControls'])}
        report['status']='passed production ISR with modeled exception entry/unstacking'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__=='__main__':main()
