"""Exercise owned NVIC API with real nested/queued interrupts, through IV/ICS."""
import argparse,json
from datetime import datetime,timezone
from unittest.mock import patch
import run_hardware_f401_interrupts as irq
import f401_flash_runner as flash
import apc

ROOT=apc.ROOT;WORK=ROOT/'build/hardware-f401-nvic'

def prepare():
    irq.WORK=WORK
    source,helper,expected=irq.prepare()
    text=source.read_text()
    replacements={
        'Write32($E000E100,$30000000);':'NVIC_IntEnable(IVT_INT_TIM2);NVIC_IntEnable(IVT_INT_TIM3);',
        'Write32($E000E180,$30000000);':'NVIC_IntDisable(IVT_INT_TIM2);NVIC_IntDisable(IVT_INT_TIM3);'}
    assert text.count(next(iter(replacements)))==1
    assert text.count('Write32($E000E180,$30000000);')==2
    for old,new in replacements.items():text=text.replace(old,new)
    # Check that a pending IRQ stays pending while its NVIC enable is clear.
    old='NVIC_IntDisable(IVT_INT_TIM2);NVIC_IntDisable(IVT_INT_TIM3);Write32($E000E280,$30000000);'
    checked=old+'''Save(Read32($E000E100) and $30000000);
  Write32($E000E200,$10000000);UnmaskIRQ;
  for I:=0 to 1000 do Barrier;
  MaskIRQ;Save(CountA);Save(Read32($E000E200) and $10000000);
  Write32($E000E280,$30000000);'''
    assert text.count(old)==2
    text=text.replace(old,checked,1)
    text=text.replace('NVIC_IntEnable(IVT_INT_TIM2);NVIC_IntEnable(IVT_INT_TIM3);',
        'NVIC_IntEnable(IVT_INT_TIM2);NVIC_IntEnable(IVT_INT_TIM3);Save(Read32($E000E100) and $30000000);')
    expected=[v for i in range(0,len(expected),20) for v in [0,0,0x10000000,0x30000000,*expected[i:i+20]]]
    assert len(expected)==384
    text=text.replace('array[0..320]','array[0..384]').replace('Results[320]','Results[384]')
    source.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    return source,helper,expected

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    tracked=['tests/run_hardware_f401_nvic.py','tests/run_hardware_f401_interrupts.py','tests/run_hardware_f401_irq.py','tests/f401_flash_runner.py','libraries/stm32/MikroNVICF401.pas','compat/libraries.py','compat/interrupts.py','compat/data/f401-vectors.json','compat/frontend.py','compat/armbuild.py','apc.py']
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'scope':'Production IV/ICS handlers and owned NVIC_IntEnable/Disable for TIM2/TIM3; actual core delivery/priority/nesting/queue/MSP/PSP. Test-only helpers supply core assembly and software pending. No peripheral timer/GPIO/DMA/FPU or timing claim.',
        'sourceHashes':{p:flash.sha(ROOT/p) for p in tracked},'fpcSha256':flash.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'cases':[]}
    output=ROOT/'reports/hardware-f401-nvic-tests.json'
    try:
        source,helper,expected=prepare()
        original=apc.build
        def build_library(*a,**kw):return original(*a,**dict(kw,libraries=['nvic-f401']))
        for profile in ('debug','release'):
            with patch.object(apc,'build',build_library):image,symbols,built=irq.build(source,profile)
            assert built['runtimeLibraries'][0]['id']=='nvic-f401'
            assert built['runtimeLibraries'][0]['sha256']==flash.sha(ROOT/'libraries/stm32/MikroNVICF401.pas')
            address=next(v for k,v in symbols.items() if k.endswith('_$$_RESULTS'))
            row={'profile':profile,'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],
                'sourceSha256':flash.sha(source),'helperSha256':flash.sha(helper),'imageSha256':flash.sha(image),
                'bindings':built['interruptBindings'],'runtimeLibraries':built['runtimeLibraries'],'expected':expected,'hardwareTested':False}
            if args.execute:
                report['hardwareAttempted']=True
                actual,metadata=flash.run(image,symbols,address,len(expected)+1,image.parent/'hardware')
                assert actual[-1]==irq.reference.MARKER,'Missing completion marker'
                assert actual[:-1]==expected,[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b][:15]
                row.update(hardwareTested=True,hardware=metadata,actual=actual[:-1],completionMarker=actual[-1])
                report['hardwareTested']=True
            report['cases'].append(row)
            print(profile,'16 NVIC API scenarios, 384 values '+('passed on physical F401' if args.execute else 'built only'),flush=True)
        report['summary']={'images':2,'scenarios':32,'exceptionDeliveries':96,'disabledPendingChecks':32,'checkedValues':768}
        report['status']='passed on physical F401' if args.execute else 'built; hardware not accessed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()
