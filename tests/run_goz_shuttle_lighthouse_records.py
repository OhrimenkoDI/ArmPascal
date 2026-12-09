"""Compare GOZ-Shuttle line, arc, and window record imports against mPARM."""

import argparse
import itertools
from pathlib import Path
import struct
from unittest.mock import patch

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC,
                               UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_A7)

import apc
from audit_goz_shuttle_arpr import FILES, module
from audit_shuttle_mainvar import PROJECT
from compat import goz_shuttle_primitive_with as bridge, goz_window_compile_with as existing
from compat.corpus import sha
from run_f767_goz_uart import EXIT, FLASH, SP, build_machine, read_symbols
from run_goz_shuttle_constellations import routine, TEXT
from run_goz_shuttle_primitive_with import record


WORK = apc.ROOT / 'build/f767-shuttle-lighthouse-records'
PROBE = 'ShuttleLighthouseProbe'
REFERENCE_SHA = '892bee46ebefcdc37e0b9039ca17f937f0ee145a0c514b94d808d81535b36afd'
NATIVE = {'window':(0x08003058,0x2000F15A,0x20020424),
          'primitive':(0x08001970,0x2000F15C,0x20023988)}
LAYOUTS = {'window':(200,68,'FIELDWINDOW','ARFIELDWINDOWS',2),
           'primitive':(1024,56,'PRIMITIVE','ARPRIMLOAD',4)}


def real_hex(value):
    return f'{struct.unpack("<I",struct.pack("<f",value))[0]:08X}'


def cases():
    data = (
        ('window',tuple(['2A']+[real_hex(value/8) for value in range(-8,8)])),
        ('primitive',tuple([real_hex(0.5),'A1']+[real_hex(value) for value in (1,2,4,6)])),
        ('primitive',tuple([real_hex(0.5),'B2']+[real_hex(value) for value in (1,2,3,0,90)]+['01'])),
        ('primitive',tuple([real_hex(1.0),'02']+[real_hex(value) for value in (-1,2,5,45,0)]+['01'])),
        ('primitive',(real_hex(0.5),'05')),
    )
    for kind, fields in data:
        cap=LAYOUTS[kind][0]
        for index,matched,error in itertools.product((0,1,cap-1,cap),(False,True),(None,*range(len(fields)))):
            mutated=[field if pos!=error else 'Z'*len(field) for pos,field in enumerate(fields)]
            yield kind,index,index if matched else index^1,tuple(mutated),error


def fixture():
    lighthouse=FILES[2].read_bytes().decode('cp1251')
    mainvar=(PROJECT/'VarConst/uMainVar.mpas').read_bytes().decode('cp1251')
    library=FILES[3].read_bytes().decode('cp1251')
    types='\n'.join(record(data,name) for data,name in ((lighthouse,'tPrimitive'),
                  (lighthouse,'tFieldWindow'),(mainvar,'tLightHouseState')))
    types='\n'.join(row.partition('//')[0].rstrip() for row in types.splitlines())
    routines='\n'.join(routine(library,f'Function {name}') for name in (
        'mHexToDWORDHL','mHexToRealHL','mHexToWORDHL','mHexToByte','Dist2'))
    bodies='\n'.join(routine(lighthouse,f'Procedure {name}') for name in ('AddPrimitive','AddFieldWindow'))
    source=f"""program {PROBE};
const cPrimitiveMaxCount=1024; cFieldWindowsMaxCount=200;
  sprLine=0x01; sprArc=0x02; deg=3.1415926535897932384626433832795/180.0;
type
{types}
  TMain = record LightHouseState:tLightHouseState; end;
var MainVar:TMain; Sample:string[160];
    arPrimLoad:array[0..cPrimitiveMaxCount] of tPrimitive;
    arFieldWindows:array[0..cFieldWindowsMaxCount] of tFieldWindow;
{routines}
{bodies}
begin AddPrimitive(Sample); AddFieldWindow(Sample); while true do; end.
"""
    path=WORK/'inputs'/(PROBE+'.mpas')
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source.replace('\n','\r\n').encode('ascii'))
    return path


def machine(image,symbols):
    if symbols is None:
        return build_machine(image)
    # The M7 model in Unicorn lacks the double-precision conversions that
    # FPC emits for Sin/Cos. A7 executes the same unprivileged FP opcodes.
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A7)
    cpu.mem_map(FLASH,0x20000)
    cpu.mem_map(0x20000000,0x80000)
    cpu.mem_write(FLASH,image)
    data=image[symbols['_etext']-FLASH:]
    if data:
        cpu.mem_write(symbols['_data'],data)
    cpu.reg_write(UC_ARM_REG_SP,SP)
    cpu.reg_write(UC_ARM_REG_LR,EXIT|1)
    return cpu


def run(image,symbols,kind,index,header,fields,error):
    cpu=machine(image,symbols)
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    cpu.reg_write(UC_ARM_REG_FPSCR,0x00C00000)
    capacity,stride,routine,table,count_offset=LAYOUTS[kind]
    if symbols is None:
        start,count,array=NATIVE[kind]
    else:
        start,=(value for name,value in symbols.items() if f'_$$_ADD{routine}$' in name)
        prefix=f'U_$P${PROBE.upper()}_$$_'
        count=symbols[prefix+'MAINVAR']+count_offset
        array=symbols[prefix+table]
    length=stride*(capacity+1)
    initial=b'\xa7'*length
    cpu.mem_write(array,initial)
    cpu.mem_write(count,index.to_bytes(2,'little'))
    text=f'______{header:04X}'+''.join(fields)+'\x00'
    cpu.mem_write(TEXT,text.encode('ascii'))
    cpu.reg_write(UC_ARM_REG_R0,TEXT)
    writes=[]

    def write(_cpu,_access,address,width,value,_data):
        location=-1 if address==count else address-array-index*stride
        writes.append((location,width,value))

    for base,size in ((array,length),(count,2)):
        cpu.hook_add(UC_HOOK_MEM_WRITE,write,begin=base,end=base+size-1)
    cpu.emu_start(start|1,EXIT,count=300000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT
    updated=index==header and index<capacity and error is None
    assert bytes(cpu.mem_read(count,2))==(index+updated).to_bytes(2,'little')
    result=bytes(cpu.mem_read(array,length))
    if index<capacity:
        lower,upper=index*stride,(index+1)*stride
        assert result[:lower]==initial[:lower] and result[upper:]==initial[upper:]
    else:
        assert result==initial
    return writes


def compare(parameters, reference, observed):
    kind,_,_,fields,error=parameters
    assert len(reference)==len(observed),(parameters,reference,observed)
    arithmetic = kind=='primitive' and error is None and int(fields[1],16)&15 in (1,2)
    differences=[]
    for (offset,width,old),(where,size,new) in zip(reference,observed):
        assert (offset,width)==(where,size),(parameters,reference,observed)
        if old==new:
            continue
        assert arithmetic and width==4 and offset in (4,8,12,16,44),(parameters,offset,hex(old),hex(new))
        assert abs(old-new)==1,(parameters,offset,hex(old),hex(new))
        differences.append((offset,old,new))
    return differences


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference',type=Path)
    parser.add_argument('--archive-only',action='store_true')
    args=parser.parse_args()
    assert sha(args.reference)==REFERENCE_SHA
    original=args.reference.read_bytes()
    rows=[(params,run(original,None,*params)) for params in cases()]
    print('mPARM',len(rows),'record parses')
    if args.archive_only:
        return
    source=fixture()
    probe=module(source)
    scopes=(bridge.primitive_load_scope(probe),bridge.field_window_scope(probe))
    for profile in ('debug','release'):
        out=WORK/profile
        with patch.object(existing,'verify_project',return_value={str(source):{s.start:s for s in scopes}}):
            apc.build(source,[],out,profile,target='STM32F767ZI')
        image=(out/(PROBE+'.bin')).read_bytes()
        symbols=read_symbols(out/(PROBE+'.symbols.txt'))
        changes=set()
        for params,expected in rows:
            changes.update(compare(params,expected,run(image,symbols,*params)))
        print(profile,len(rows),'matching stores and counters, Real32 differences', sorted(changes))


if __name__=='__main__':
    main()
