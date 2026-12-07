"""Physical NVIC probe through IV/ICS frontend and production startup."""
import argparse,json,struct
from datetime import datetime,timezone
from unittest.mock import patch
import apc
from compat import armbuild
import run_hardware_f401_irq as reference
import f401_flash_runner as flash

ROOT=apc.ROOT;WORK=ROOT/'build/hardware-f401-interrupts'


def prepare():
    reference.WORK=WORK/'reference-input'
    explicit,expected=reference.prepare();text=explicit.read_text()
    a=text.index('function ReadIPSR:');b=text.index('procedure WaitFor(')
    helpers=text[a:b].replace("procedure RunOnPSP;external name 'APC_RunOnPSP';\n",'')
    helper='''unit IRQHardwareHelpers;
{$mode objfpc}{$H-}
interface
function ReadIPSR:longword;
function ReadCONTROL:longword;
function ReadSP:longword;
procedure Barrier;
procedure MaskIRQ;
procedure UnmaskIRQ;
procedure RunOnPSP(CodePointer:pointer;StackAddress:longword);
implementation
'''+helpers+'''procedure RunOnPSP(CodePointer:pointer;StackAddress:longword);assembler;nostackframe;
asm
  push {r4,lr}
  mov r3,r0
  mrs r4,control
  msr psp,r1
  mov r0,#2
  msr control,r0
  isb
  blx r3
  msr control,r4
  isb
  pop {r4,pc}
end;
end.
'''
    text=text[:a]+text[b:]
    text=text.replace('{$mode objfpc}{$H-}','uses IRQHardwareHelpers;')
    for vector,name in ((15,'SysTick'),(44,'TIM2'),(45,'TIM3')):
        text=text.replace(f"public name 'APC_ISR_{vector}';",f'iv IVT_INT_{name}; ics ICS_AUTO;')
    text=text.replace("procedure Scenario;public name 'APC_SCENARIO';",'procedure Scenario;')
    text=text.replace('else RunOnPSP;','else RunOnPSP(@Scenario,$2000E000);')
    text=text.replace('longword','dword').replace('ptruint','dword')
    folder=WORK/'input';folder.mkdir(parents=True,exist_ok=True)
    source=folder/'HardwareIRQProbe.mpas';unit=folder/'IRQHardwareHelpers.pas'
    for p,s in [(source,text),(unit,helper)]:p.write_bytes(s.replace('\n','\r\n').encode('ascii'))
    return source,unit,expected


def build(source,profile):
    # Test-only explicit helper unit supplies core assembly operations; it does
    # not alter the startup, ISR bindings, generated bodies or wrapper code.
    original=armbuild.build
    def build_with_helpers(cfg,profile,backend):
        cfg=dict(cfg,unitPaths=[*cfg['unitPaths'],source.parent])
        return original(cfg,profile,backend)
    out=WORK/profile
    with patch.object(armbuild,'build',build_with_helpers):
        built=apc.build(source,[],out,profile,target='STM32F401CC')
    image=out/(source.stem+'.bin')
    symbols={p[2]:int(p[0],16) for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
    assert symbols['_bss_end']<0x2000d000
    assert sorted(b['vectorIndex'] for b in built['interruptBindings'])==[15,44,45]
    return image,symbols,built


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
        'productionFrontend':True,'productionStartup':True,
        'scope':'Actual IV/ICS_AUTO source through apc.build; unmodified production startup generator. Explicit FPC helper unit only supplies core assembly/MSP-PSP switching. Real NVIC delivery, nesting, priorities, return and local canaries. No peripheral timer, GPIO, FPU or timing claim.',
        'sourceHashes':{p:flash.sha(ROOT/p) for p in ['tests/run_hardware_f401_interrupts.py',
            'tests/run_hardware_f401_irq.py','tests/f401_flash_runner.py','compat/interrupts.py',
            'compat/data/f401-vectors.json','compat/frontend.py','compat/armbuild.py','apc.py']},
        'fpcSha256':flash.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'cases':[]}
    output=ROOT/'reports/hardware-f401-interrupt-tests.json'
    try:
        source,helper,expected=prepare()
        for profile in ('debug','release'):
            image,symbols,built=build(source,profile)
            address=next(v for k,v in symbols.items() if k.endswith('_$$_RESULTS'))
            row={'profile':profile,'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],
                'sourceSha256':flash.sha(source),'helperSha256':flash.sha(helper),
                'startupSha256':flash.sha(image.parent/'core-board/startup.s'),
                'imageSha256':flash.sha(image),'bindings':built['interruptBindings'],'expected':expected,'hardwareTested':False}
            if args.execute:
                report['hardwareAttempted']=True
                actual,metadata=flash.run(image,symbols,address,len(expected)+1,image.parent/'hardware')
                assert actual[-1]==reference.MARKER,('Missing completion',hex(actual[-1]))
                assert actual[:-1]==expected,[(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b][:15]
                row.update(hardwareTested=True,hardware=metadata,actual=actual[:-1],completionMarker=actual[-1])
                report['hardwareTested']=True
            report['cases'].append(row)
            print(profile,'16 production NVIC scenarios, 320 values '+('passed on physical F401' if args.execute else 'built only'),flush=True)
        report['summary']={'images':2,'scenarios':32,'exceptionDeliveries':96,'checkedValues':640}
        report['status']='passed production ISR on physical F401' if args.execute else 'built; hardware not accessed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__=='__main__':main()
