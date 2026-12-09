"""Compare binary32 GOZ-Window startup Pow with the archived machine code."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_S0, UC_ARM_REG_S1, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_A7)

from run_f767_goz_uart import EXIT, FLASH, REF_SHA, SP, read_symbols


CASES = ((0,0),(0,-1),(-2,.5),(-2,3),(-2,2),(2,0),(2,-3),
         (.8660254,.1),(.8660254,-.9),(.5235988,.1),(1.5,2.4))


def run(image, entry, operands, symbols=None):
    # Unicorn's Cortex-M7 CPU model lacks the F64 conversions emitted for
    # System.Ln/Exp. The Cortex-A7 model executes the same unprivileged FP opcodes.
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A7)
    cpu.mem_map(FLASH,0x20000)
    cpu.mem_map(0x20000000,0x80000)
    cpu.mem_write(FLASH,image)
    if symbols is not None:
        cpu.mem_write(symbols['_data'],image[symbols['_etext']-FLASH:])
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    cpu.reg_write(UC_ARM_REG_SP,SP)
    cpu.reg_write(UC_ARM_REG_LR,EXIT|1)
    args=(UC_ARM_REG_S0,UC_ARM_REG_S1) if symbols is None else (UC_ARM_REG_R0,UC_ARM_REG_R1)
    for reg,value in zip(args,operands):
        cpu.reg_write(reg,struct.unpack('<I',struct.pack('<f',value))[0])
    cpu.emu_start(entry|1,EXIT,count=160000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT
    return cpu.reg_read(args[0]),cpu.reg_read(UC_ARM_REG_FPSCR)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native',type=Path)
    parser.add_argument('artifacts',type=Path,nargs='+')
    args=parser.parse_args()
    native=args.native.read_bytes()
    assert hashlib.sha256(native).hexdigest()==REF_SHA
    expected=[run(native,0x0800827C,args) for args in CASES]
    for folder in args.artifacts:
        meta=json.loads((folder/'build-result.json').read_bytes())
        name=Path(meta['elf']).stem
        image=(folder/(name+'.bin')).read_bytes()
        assert hashlib.sha256(image).hexdigest()==meta['sha256']
        symbols=read_symbols(folder/(name+'.symbols.txt'))
        entry=symbols['MIKROPOWGOZF767_$$_POW$SINGLE$SINGLE$$SINGLE']
        distances,flag_diff=[],[]
        for case,(legacy,flags) in zip(CASES,expected):
            value,current=run(image,entry,case,symbols)
            assert abs(legacy-value)<=1 if case[0]>0 else legacy==value,(case,hex(value),hex(legacy))
            distances.append(abs(legacy-value))
            if flags&0x9f!=current&0x9f:
                flag_diff.append([case,flags&0x9f,current&0x9f])
        print(json.dumps({'profile':meta['profile'],'sha256':meta['sha256'],'cases':len(CASES),
                          'maxUlp':max(distances),'differentResultCases':sum(v!=0 for v in distances),
                          'stickyDifferences':flag_diff}))


if __name__=='__main__':
    main()
