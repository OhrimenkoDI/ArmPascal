"""Run exact GOZ-Shuttle uLibProc with the shared F767 compatibility runtime."""

import argparse
import itertools
from pathlib import Path
import struct

from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_S0, UC_ARM_REG_S1, UC_ARM_REG_S2,
                               UC_ARM_REG_S3, UC_ARM_REG_SP)

import apc
from audit_goz_shuttle_arpr import FILES
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, read_symbols, store
from run_f767_goz_window_vector_real import binary32, vector_inputs
from run_goz_shuttle_lighthouse_records import REFERENCE_SHA


WORK=apc.ROOT/'build/f767-shuttle-libproc'
PROBE='ShuttleLibProcProbe'
FIXES=('goz-shuttle-strtofloat','goz-shuttle-vector-real','goz-shuttle-atan2','goz-shuttle-position-char')
DECIMAL, VECTOR, ANGLE = 0x08000950, 0x08012BF8, 0x08012F38
MEM=0x20065000
WORDS=(UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)
SINGLES=(UC_ARM_REG_S0,UC_ARM_REG_S1,UC_ARM_REG_S2,UC_ARM_REG_S3)


def fixture():
    path=WORK/'inputs'/(PROBE+'.mpas')
    path.parent.mkdir(parents=True,exist_ok=True)
    code=f"""program {PROBE};
uses uLibProc;
var Sample:string[80]; X,Y,C,S,Z:Real;
begin
  CosSinBetween2Vectors(1.0,0.0,0.0,1.0,C,S);
  Z:=ArcTan2(Y,X)+NumStrF(Sample,1);
  while true do;
end.
"""
    path.write_bytes(code.replace('\n','\r\n').encode('ascii'))
    return path


def observe(image,symbols,kind,values,mode):
    cpu=build_machine(image,symbols)
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    cpu.reg_write(UC_ARM_REG_FPSCR,mode<<22)
    if kind=='decimal':
        address=DECIMAL if symbols is None else next(a for name,a in symbols.items() if '_$$_PARSEDECIMAL$' in name)
        cpu.mem_write(MEM,values+b'\0')
        cpu.reg_write(UC_ARM_REG_R0,MEM)
        cpu.reg_write(UC_ARM_REG_R1,len(values))
    elif kind=='angle':
        address=ANGLE if symbols is None else next(a for name,a in symbols.items() if '_$$_ARCTAN2$' in name)
        for i,value in enumerate(values):
            store(cpu,MEM+i*4,value)
        cpu.reg_write(UC_ARM_REG_R0,MEM)
        cpu.reg_write(UC_ARM_REG_R1,MEM+4)
    else:
        address=VECTOR if symbols is None else next(a for name,a in symbols.items() if '_$$_COSSINBETWEEN2VECTORS$' in name)
        for register,value in zip(SINGLES if symbols is None else WORDS,values):
            cpu.reg_write(register,value)
        if symbols is None:
            cpu.reg_write(UC_ARM_REG_R0,MEM)
            cpu.reg_write(UC_ARM_REG_R1,MEM+4)
        else:
            cpu.mem_write(cpu.reg_read(UC_ARM_REG_SP), struct.pack('<II',MEM,MEM+4))
    cpu.emu_start(address|1,EXIT,count=100000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT,(kind,values,mode,hex(cpu.reg_read(UC_ARM_REG_PC)))
    result=bytes(cpu.mem_read(MEM,8)) if kind=='vector' else cpu.reg_read(UC_ARM_REG_S0 if symbols is None else UC_ARM_REG_R0)
    return result,cpu.reg_read(UC_ARM_REG_FPSCR)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference',type=Path)
    args=parser.parse_args()
    assert sha(args.reference)==REFERENCE_SHA
    original=args.reference.read_bytes()
    cases=[]
    cases.extend(('decimal',text) for text in (b'1.5',b'1.25',b'-0.0',b'123.456',b'-12.3456',b'123456789.123456789'))
    cases.extend(('vector',row) for row in vector_inputs())
    cases.extend(('angle',tuple(map(binary32,row))) for row in ((0,1),(1,0),(1,1),(1,-1),(-1,1),(-1,-1),(3,-4)))
    matrix=[(kind,values,mode) for (kind,values),mode in itertools.product(cases,range(4))]
    expected=[observe(original,None,*arguments) for arguments in matrix]
    source=fixture()
    for profile in ('debug','release'):
        out=WORK/profile
        apc.build(source,[FILES[3]],out,profile,target='STM32F767ZI',fixes=FIXES)
        symbols=read_symbols(out/(PROBE+'.symbols.txt'))
        image=(out/(PROBE+'.bin')).read_bytes()
        for parameters,wanted in zip(matrix,expected):
            got=observe(image,symbols,*parameters)
            assert got==wanted,(parameters,wanted,got)
        print(profile,len(matrix),'decimal, vector, angle and FPSCR results match mPARM')


if __name__=='__main__':
    main()
