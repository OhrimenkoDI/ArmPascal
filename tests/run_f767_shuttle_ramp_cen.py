"""Compare all three mixed timer/ordinary Byte ramp decisions to mPARM."""

import argparse
import itertools
from pathlib import Path
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0

import apc
from compat import goz_shuttle_ramp_with as ramp, goz_window_compile_with as existing
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, read_symbols, store
from run_goz_shuttle_lighthouse_records import REFERENCE_SHA


WORK=apc.ROOT/'build/f767-shuttle-ramp-cen'
NAME='ShuttleRampCenProbe'
UNIT='uRampCen'
GATES={5:(0x08003452,0x0800347E,0x080034B8,0x2000BA35,0x40000C00,'srdL'),
       2:(0x080034B8,0x080034E4,0x0800351E,0x2000BA89,0x40000000,'srdR'),
       3:(0x08003D40,0x08003D6C,0x08003DA6,0x2000B985,0x40000400,'srdLift')}


def fixtures():
    root=WORK/'inputs'
    root.mkdir(exist_ok=True,parents=True)
    layout='\n'.join(['tSpeedRampData=record',
                      *(f'  {names.replace(" ",",")}: {kind};' for names,kind in ramp.FIELD_SEQUENCE),
                      'end;'])
    names='\n'.join(f'function Gate{number}:Byte;' for number in GATES)
    bodies='\n'.join(f'''function Gate{number}:Byte;
begin
  if (TIM{number}_CR1.CEN = 0)or({field}.run_state=crsSTOP) then Result:=1 else Result:=0;
end;''' for number,(*_,field) in GATES.items())
    owner=f"""unit {UNIT};
interface
const crsSTOP=0;
type
{layout}
var srdL,srdR,srdLift:tSpeedRampData;
{names}
implementation
{bodies}
procedure CaseReference;
begin
  case srdL.run_state of crsSTOP: begin srdL.run_state:=1; end; end;
end;
end.
"""
    main=f"""program {NAME};
uses {UNIT};
var Marker:Byte;
begin Marker:=Gate5+Gate2+Gate3; while true do; end.
"""
    paths=[]
    for name,text in ((NAME,main),(UNIT,owner)):
        path=root/(name+'.mpas')
        path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
        paths.append(path)
    return paths


def check(image,symbols,number,control,state):
    start,taken,skip,address,reg,field=GATES[number]
    cpu=build_machine(image,symbols)
    end=skip
    if symbols is None:
        cpu.hook_add(UC_HOOK_CODE,lambda core,*_: core.emu_stop(),begin=taken,end=taken)
    else:
        start,=(value for name,value in symbols.items() if f'_$$_GATE{number}$$' in name)
        address=symbols[f'U_${UNIT.upper()}_$$_{field.upper()}']+1
        end=EXIT
    store(cpu,reg,control)
    cpu.mem_write(address,bytes([state,0xA7,0x6C,0x9B]))
    reads=[]

    def read(core,_operation,location,width,_value,_data):
        reads.append((location,width,int.from_bytes(core.mem_read(location,width),'little')))

    cpu.hook_add(UC_HOOK_MEM_READ,read,begin=reg,end=reg+3)
    cpu.hook_add(UC_HOOK_MEM_READ,read,begin=address,end=address+3)
    cpu.emu_start(start|1,end,count=1000)
    pc=cpu.reg_read(UC_ARM_REG_PC)
    if symbols is None:
        assert pc in (taken,skip)
        result=pc==taken
    else:
        assert pc==EXIT
        result=cpu.reg_read(UC_ARM_REG_R0)
    assert result==((control&1)==0 or state==0)
    assert reads==[(reg,4,control),(address,1,state)],(number,control,state,reads)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference',type=Path)
    args=parser.parse_args()
    assert sha(args.reference)==REFERENCE_SHA
    original=args.reference.read_bytes()
    cases=list(itertools.product(GATES,(0,1,0xFFFFFFFE,0xFFFFFFFF),(0,1,4,255)))
    for params in cases:
        check(original,None,*params)
    source,owner=fixtures()
    for profile in ('debug','release'):
        out=WORK/profile
        with patch.object(existing,'verify_project',return_value={str(owner):{}}):
            apc.build(source,[owner],out,profile,target=ramp.TARGET)
        image=(out/(NAME+'.bin')).read_bytes()
        symbols=read_symbols(out/(NAME+'.symbols.txt'))
        for params in cases:
            check(image,symbols,*params)
        print(profile,len(cases),'identical eager timer and byte read traces')


if __name__=='__main__':
    main()
