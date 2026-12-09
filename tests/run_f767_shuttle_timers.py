"""Compare GOZ-Shuttle timer setup with mPARM and prove isolated UIF clears."""

import argparse
from pathlib import Path

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC

import apc
from audit_shuttle_mainvar import PROJECT
from compat import f767_timer_registers as timer
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, read_symbols, store
from run_goz_shuttle_lighthouse_records import REFERENCE_SHA


WORK=apc.ROOT/'build/f767-shuttle-timers'
PROBE='ShuttleTimersProbe'
LIBRARIES=('gpio-f767','nvic-f767','pwm-goz-f767',timer.LIBRARY)
INIT=(0x08018154,0x08018352)
APB1ENR=0x40023840
TIMER4_INTERRUPT=(0x080196D8,0x080196F6)
INPUTS=set(timer.REGISTERS.values())|{APB1ENR}


def fixture():
    body=(PROJECT/'Timer/uTimers.mpas').read_bytes().decode('cp1251').splitlines()
    start=next(i for i,row in enumerate(body[42:],42) if row.strip()=='Procedure TimersInit;')
    stop=body.index('end;',start)+1
    exact='\n'.join(row.partition('//')[0].rstrip() for row in body[start:stop])
    operations='\n'.join(f'''procedure Check{number};
begin
  if UIF_TIM{number}_SR_bit then begin
    TIM{number}_SR.UIF := 0;
  end;
end;''' for number in timer.TIMERS)
    code=f"""program {PROBE};
var DIRTIM2:sbit at GPIOB_ODR.9;
    DIRTIM3:sbit at GPIOA_ODR.15;
    DIRTIM5:sbit at GPIOD_ODR.15;
{exact}
{operations}
begin TimersInit; Check2; Check3; Check4; Check5; while true do; end.
"""
    path=WORK/'inputs'/(PROBE+'.mpas')
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(code.replace('\n','\r\n').encode('ascii'))
    return path


def bounds(symbols, suffix):
    start,=(address for name,address in symbols.items() if name.endswith(suffix))
    return start,min(address for address in symbols.values() if start<address<EXIT)


def trace(image,symbols,code,addresses,initial):
    cpu=build_machine(image,symbols)
    for address,value in initial.items():
        store(cpu,address,value)
    writes=[]
    start,stop=code

    def access(core,event,address,size,value,_):
        if not (address in addresses and start<=core.reg_read(UC_ARM_REG_PC)<stop):
            return
        if event==UC_MEM_READ:
            value=int.from_bytes(core.mem_read(address,size),'little')
        writes.append(('read' if event==UC_MEM_READ else 'write',address,size,value))

    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,access,begin=0x40000000,end=0x4002FFFF)
    cpu.emu_start(start|1,EXIT,count=300000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT
    return writes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference',type=Path)
    args=parser.parse_args()
    assert sha(args.reference)==REFERENCE_SHA
    original=args.reference.read_bytes()
    masks=(0,0x55555555,0xAAAAAAAA,0xFFFFFFFF)
    init=[{address:pattern for address in INPUTS} for pattern in masks]
    expected=[trace(original,None,INIT,INPUTS,seed) for seed in init]
    base=timer.TIMERS[4]+timer.OFFSETS['sr']
    legacy_ack=trace(original,None,TIMER4_INTERRUPT,{base},{base:1})
    assert legacy_ack==[('read',base,4,1),('read',base,4,1),('write',base,4,0)],legacy_ack
    source=fixture()
    for profile in ('debug','release'):
        out=WORK/profile
        apc.build(source,[],out,profile,target='STM32F767ZI',libraries=LIBRARIES)
        symbols=read_symbols(out/(PROBE+'.symbols.txt'))
        image=(out/(PROBE+'.bin')).read_bytes()
        for seed,old in zip(init,expected):
            new=trace(image,symbols,bounds(symbols,'_$$_TIMERSINIT'),INPUTS,seed)
            assert new==old,(profile,old,new)
        for number,address in timer.TIMERS.items():
            address+=timer.OFFSETS['sr']
            for initial in (0,1,0x1E5E,0x1E5F):
                got=trace(image,symbols,bounds(symbols,f'_$$_CHECK{number}'),{address},{address:initial})
                wanted=[('read',address,4,initial)]
                if initial&1:
                    wanted.append(('write',address,4,timer.STATUS_PRESERVE))
                assert got==wanted,(profile,got,wanted)
        new_ack=trace(image,symbols,bounds(symbols,'_$$_CHECK4'),{base},{base:1})[-1]
        newly_pending=1|0x10
        assert (newly_pending & legacy_ack[-1][3],newly_pending & new_ack[3]) == (0,0x10)
        print(profile,len(init),'exact timer setup traces;',4*4,'UIF trace cases and preserved competing event')


if __name__=='__main__':
    main()
