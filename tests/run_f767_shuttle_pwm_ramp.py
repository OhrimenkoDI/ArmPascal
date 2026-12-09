"""Compare GOZ-Shuttle's exact TIM9 ramp against the saved mPARM implementation."""

import argparse
import itertools
from pathlib import Path
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC

import apc
from audit_goz_shuttle_arpr import module
from audit_shuttle_mainvar import PROJECT
from compat import f767_timer_registers as timer, goz_shuttle_pwm_predicate as predicate
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, read_symbols, store
from run_goz_shuttle_lighthouse_records import REFERENCE_SHA


WORK=apc.ROOT/'build/f767-shuttle-pwm-ramp'
NAME='ShuttlePwmRampProbe'
CCR1,CCR2=0x40014034,0x40014038
FLAGS=0x2000F008
OLD_ENTRY=0x08004A78
OLD_MODE,OLD_TIMER=0x2000EBC2,0x2000E9CC


def fixture():
    pwm=module(PROJECT/'Timer/uPWM.mpas')
    body=' '.join(t.text for t in pwm.tokens if 15<=t.line<=61)
    files={NAME:f'program {NAME}; uses uPWM; begin PWMRamp; while true do; end.\n',
           'uPWM':f'''unit uPWM;
interface
uses uPerf;
procedure PWMRamp;
implementation
{body}
end.
''',
           'uPerf':'''unit uPerf;
interface
var SetDC:Byte; TimerDCDrive:Word;
    InpProg:DWord; absolute 0x2000F008;
    ixKF1Ready:sbit at InpProg.15;
implementation
end.
'''}
    root=WORK/'inputs'
    root.mkdir(exist_ok=True,parents=True)
    paths=[]
    for unit,text in files.items():
        path=root/(unit+'.mpas')
        path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
        paths.append(path)
    return paths


def run(image,symbols,active,mode,ready,ccr1,ccr2):
    cpu=build_machine(image,symbols)
    if symbols is None:
        start,mode_address,timer_address=OLD_ENTRY,OLD_MODE,OLD_TIMER
    else:
        start=symbols['UPWM_$$_PWMRAMP']
        mode_address=symbols['U_$UPERF_$$_SETDC']
        timer_address=symbols['U_$UPERF_$$_TIMERDCDRIVE']
    store(cpu,FLAGS,0x991402AD|(ready<<15))
    store(cpu,CCR1,ccr1)
    store(cpu,CCR2,ccr2)
    cpu.mem_write(mode_address,bytes([mode]))
    cpu.mem_write(timer_address,active.to_bytes(2,'little'))
    traced=[]
    addresses={FLAGS:('ready',4),CCR1:('cc1',4),CCR2:('cc2',4),
               mode_address:('mode',1),timer_address:('timer',2)}

    def access(core,event,address,size,value,_):
        name,width=addresses[address]
        assert size==width,(name,size,width)
        read=event==UC_MEM_READ
        if read:
            value=int.from_bytes(core.mem_read(address,size),'little')
        traced.append(('read' if read else 'write',name,value))

    for address,(_,width) in addresses.items():
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,access,begin=address,end=address+width-1)
    cpu.emu_start(start|1,EXIT,count=3000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT
    result=tuple(int.from_bytes(cpu.mem_read(base,width),'little') for base,width in ((mode_address,1),(CCR1,4),(CCR2,4)))
    return traced,result


def control_trace(events):
    result=[]
    for event in events:
        if result and result[-1]==event and event[0]=='read' and event[1] in ('cc1','cc2'):
            continue
        result.append(event)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference',type=Path)
    args=parser.parse_args()
    assert sha(args.reference)==REFERENCE_SHA
    original=args.reference.read_bytes()
    candidates=(0,1,4,5,98,99,100,101)
    cases=list(itertools.product((0,1),(0,1,2,255),(False,True),candidates,candidates))
    old=[run(original,None,*arguments) for arguments in cases]
    source,pwm,perf=fixture()
    for profile in ('debug','release'):
        out=WORK/profile
        with patch.object(predicate,'verify_project',return_value={str(pwm):{}}):
            apc.build(source,[pwm,perf],out,profile,target='STM32F767ZI',libraries=(timer.LIBRARY,))
        image=(out/(NAME+'.bin')).read_bytes()
        symbols=read_symbols(out/(NAME+'.symbols.txt'))
        different=0
        for arguments,expected in zip(cases,old):
            observed=run(image,symbols,*arguments)
            if observed!=expected:
                different+=1
                assert observed[1]==expected[1] and control_trace(observed[0])==control_trace(expected[0]),(arguments,expected,observed)
        print(profile,len(cases),'matching state and gates, repeated PWM-read differences',different)


if __name__=='__main__':
    main()
