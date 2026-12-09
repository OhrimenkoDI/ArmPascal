"""Compare GOZ-Shuttle constellation imports and all partial parse failures."""

import argparse
import itertools
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC,
                               UC_ARM_REG_FPSCR, UC_ARM_REG_PC, UC_ARM_REG_R0)

import apc
from audit_goz_shuttle_arpr import FILES, module
from audit_shuttle_mainvar import PROJECT
from compat import goz_shuttle_primitive_with as bridge, goz_window_compile_with as existing
from run_f767_goz_uart import EXIT, build_machine, read_symbols
from run_goz_shuttle_primitive_with import record
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-shuttle-constellations'
PROBE = 'ShuttleConstellationProbe'
ARCHIVE = {
    'Add': (0x08002E14, 0x08002F2A, (0x08002F2C, 0x08002F30)),
    'Word': (0x080006E8, 0x0800076A, ()),
    'Real': (0x0800076C, 0x0800078A, ()),
    'DWord': (0x080004E0, 0x08000566, ()),
}
ARCHIVE_COUNT, ARCHIVE_ARRAY = 0x2000F158, 0x2000D5F0
TEXT = 0x20065000
WIDTH, CAPACITY = 20, 250
WORDS = (0x3F800000,0x80000000,0x7FC00001,0x11223344,0xFEDCBA98)


def routine(source, header):
    lines=source.splitlines()
    entry=next(i for i,row in enumerate(lines) if row.startswith(header) and lines[i+1].strip()=='var')
    stop=lines.index('end;',entry)+1
    return '\n'.join(line.partition('//')[0].rstrip() for line in lines[entry:stop])


def fixture():
    source=FILES[2].read_bytes().decode('cp1251')
    owner=(PROJECT/'VarConst/uMainVar.mpas').read_bytes().decode('cp1251')
    library=FILES[3].read_bytes().decode('cp1251')
    types='\n'.join(record(data,name) for data,name in ((source,'tConstellations'),(owner,'tLightHouseState')))
    types='\n'.join(line.partition('//')[0].rstrip() for line in types.splitlines())
    routines='\n'.join(routine(library, f'Function {name}') for name in ('mHexToDWORDHL','mHexToRealHL','mHexToWORDHL'))
    add=routine(source,'Procedure AddDistLighToLigh')
    text=f"""program {PROBE};
const cConstellationsMaxCount=250;
type
{types}
  TMain = record LightHouseState:tLightHouseState; end;
var MainVar:TMain;
    arConstellations:array[0..cConstellationsMaxCount-1] of tConstellations;
    Sample:string[64];
{routines}
{add}
begin AddDistLighToLigh(Sample); while true do; end.
"""
    path=WORK/'inputs'/(PROBE+'.mpas')
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    return path


def case(image, symbols, index, input_index, fail_access):
    cpu=build_machine(image,symbols)
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    cpu.reg_write(UC_ARM_REG_FPSCR,0x00C00000)
    if symbols is None:
        start=ARCHIVE['Add'][0]
        count,array=ARCHIVE_COUNT,ARCHIVE_ARRAY
    else:
        start,=(value for name,value in symbols.items() if '_$$_ADDDISTLIGHTOLIGH$' in name)
        prefix=f'U_$P${PROBE.upper()}_$$_'
        count,array=(symbols[prefix+name] for name in ('MAINVAR','ARCONSTELLATIONS'))
    physical=bytearray(b'\xa7'*(WIDTH*CAPACITY))
    cpu.mem_write(array,bytes(physical))
    cpu.mem_write(count,index.to_bytes(2,'little'))
    words=[f'{bits:08X}' for bits in WORDS]
    if fail_access is not None:
        words[fail_access]='ZZZZZZZZ'
    data=f'______{input_index:04X}'+''.join(words)+'\x00'
    cpu.mem_write(TEXT,data.encode('ascii'))
    cpu.reg_write(UC_ARM_REG_R0,TEXT)
    writes=[]

    def write(_cpu,_access,address,width,value,_data):
        writes.append(('count' if address==count else address-array,width,value))

    cpu.hook_add(UC_HOOK_MEM_WRITE,write,begin=count,end=count+1)
    cpu.hook_add(UC_HOOK_MEM_WRITE,write,begin=array,end=array+len(physical)-1)
    cpu.emu_start(start|1,EXIT,count=3000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT
    expected=[]
    if index==input_index and index<CAPACITY:
        end=len(WORDS) if fail_access is None else fail_access+1
        for i,bits in enumerate(WORDS[:end]):
            value=0xffffffff if i==fail_access else bits
            location=WIDTH*index+4*i
            physical[location:location+4]=value.to_bytes(4,'little')
            expected.append((location,4,value))
        if fail_access is None:
            index+=1
            expected.append(('count',2,index))
    assert bytes(cpu.mem_read(count,2))==index.to_bytes(2,'little')
    assert bytes(cpu.mem_read(array,len(physical)))==physical
    assert writes==expected,(input_index, fail_access, writes, expected)
    return writes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only',action='store_true')
    args=parser.parse_args()
    cases=[(index,input_index,error) for index,(matched,error) in itertools.product(
        (0,1,137,249,250,65535), itertools.product((False,True),(None,0,1,2,3,4)))
        for input_index in (index if matched else index^1,)]
    image=native(ARCHIVE)
    for params in cases:
        case(image,None,*params)
    print('mPARM',len(cases),'exact parser stores and counters')
    if args.archive_only:
        return
    source=fixture()
    for profile in ('debug','release'):
        out=WORK/profile
        probe=module(source)
        scope=bridge.constellation_scope(probe)
        with patch.object(existing,'verify_project',return_value={str(source):{scope.start:scope}}):
            apc.build(source,[],out,profile,target='STM32F767ZI')
        image=(out/(PROBE+'.bin')).read_bytes()
        symbols=read_symbols(out/(PROBE+'.symbols.txt'))
        for params in cases:
            case(image,symbols,*params)
        print(profile,len(cases),'exact parser stores and counters')


if __name__=='__main__':
    main()
