"""Run both archived arPr[0] blocks in new ARM Pascal binaries."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_R3)

import apc
from audit_goz_shuttle_arpr import ARRAY, BLOCKS, COORDS, FIELD, FILES, WORK
from audit_goz_shuttle_arpr import machine_cases, module
from compat import goz_shuttle_primitive_with as bridge, goz_window_compile_with as existing
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, read_symbols, store


def record(source, name):
    marker = f'  {name} = record'
    first = source.index(marker)
    last = source.index('\r\n  end;',first) + len('\r\n  end;')
    return source[first:last]


def make_fixture():
    cycle,_,lighthouse,lib=FILES
    original=module(cycle)
    places=bridge.verified_scopes(original)
    types=lighthouse.read_bytes().decode('cp1251')
    code=['program ShuttlePrimitiveProbe;', 'type', record(types,'tPrimitive'), record(types,'tFieldWindow'),
          'const sprLine = 1;',
          'var arPr:array[0..1023] of tPrimitive; FieldWindow:tFieldWindow;',
          '    AllFlags:DWord; boTake:sbit at AllFlags.0;']
    math=lib.read_bytes().decode('cp1251').splitlines()
    start=next(i for i,row in enumerate(math) if row.startswith('Function Dist2') and math[i+1]=='var')
    stop=math.index('end;',start)
    code.extend(math[start:stop+1])
    for number,(first,scope) in enumerate(places.items(),1):
        block=' '.join(t.text for t in original.tokens[first:scope.end+2])
        code.extend([f'procedure StorePrimitive{number};','begin',block,'  boTake := 1;','end;'])
    code+=['begin','  StorePrimitive1; StorePrimitive2;','  while true do;','end.']
    fixture=WORK/'inputs'/'ShuttlePrimitiveProbe.mpas'
    fixture.parent.mkdir(exist_ok=True,parents=True)
    data='\n'.join(code).replace('\r\n','\n').replace('\n','\r\n').encode('cp1251')
    fixture.write_bytes(data)
    return fixture


def check_case(image,symbols,case):
    program='P$SHUTTLEPRIMITIVEPROBE'
    array=symbols[f'U_${program}_$$_ARPR']
    field=symbols[f'U_${program}_$$_FIELDWINDOW']
    flags=symbols[f'U_${program}_$$_ALLFLAGS']
    number=next(i for i,(entry,*rest) in enumerate(BLOCKS,1) if entry==case['entry'])
    routine=symbols[f'{program}_$$_STOREPRIMITIVE{number}']
    cpu=build_machine(image,symbols)
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    cpu.reg_write(UC_ARM_REG_FPSCR,0x00C00000)
    cpu.reg_write(UC_ARM_REG_LR,EXIT|1)
    for offset,value in zip(COORDS,case['fieldWindow']):
        store(cpu,field+offset,value)
    cpu.mem_write(array,b'\xa7'*112)
    store(cpu,flags,0xFF00AA00)
    trace=[]
    arguments=[]

    def memory(core,op,address,width,value,_):
        direction='read' if op==UC_MEM_READ else 'write'
        if direction=='read':
            value=int.from_bytes(core.mem_read(address,width),'little')
        canonical=(ARRAY+address-array) if array<=address<array+112 else FIELD+address-field
        trace.append((direction,canonical,width,value))

    for base,size in ((array,112),(field,68)):
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=base,end=base+size-1)
    distance,=(address for name,address in symbols.items() if '_$$_DIST2$' in name)
    def capture(core,_address,_width,_user):
        arguments.append(tuple(core.reg_read(register) for register in
                               (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)))
    cpu.hook_add(UC_HOOK_CODE,capture,begin=distance,end=distance)
    cpu.emu_start(routine|1,EXIT,count=3000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT
    assert int.from_bytes(cpu.mem_read(flags,4),'little')==0xFF00AA01
    expected=case['trace']
    assert trace[:10]==expected[:10] and trace[-1]==expected[-1],(number,trace,expected)
    assert sorted(trace[10:-1])==sorted(expected[10:-1]),(number,trace,expected)
    assert arguments==[case['dist2Args']],(number,arguments,case['dist2Args'])
    original=bytearray(b'\xa7'*112)
    for kind,address,width,value in expected:
        if kind=='write':
            at=address-ARRAY
            original[at:at+width]=value.to_bytes(width,'little')
    assert bytes(cpu.mem_read(array,112))==original
    return tuple(address-ARRAY for _,address,_,_ in trace[10:-1])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    args=parser.parse_args()
    fixture=make_fixture()
    cases=machine_cases()
    for profile in ('debug','release'):
        out=WORK/'arm'/profile
        if not args.reuse:
            def fixture_scopes(modules,_,target):
                assert target==bridge.TARGET
                probe,=(m for m in modules if m.path==str(fixture))
                return {probe.path:bridge.verified_scopes(probe)}
            with patch.object(existing,'verify_project',fixture_scopes):
                apc.build(fixture,[],out,profile,target=bridge.TARGET)
        name=fixture.stem
        symbols=read_symbols(out/(name+'.symbols.txt'))
        image=out/(name+'.bin')
        orders={check_case(image.read_bytes(),symbols,case) for case in cases}
        print(profile,len(cases),'matched writes, parameters and result',sha(image),sorted(orders))


if __name__=='__main__':
    main()
