"""Check both named SRAM4 buffers and copied RoketPas copy routines on ARM."""

import argparse
import json
import re
import struct
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.preprocessor import preprocess
from compat.project import read_source
from compat.roket_i2c4_bdma import apply_project, plan
from compat.targets import get_target
from run_f767_goz_uart import read_symbols


WORK = apc.ROOT / 'build/roket-i2c4-bdma-buffers'
NAME = 'RoketBDMABufferProbe'
TARGET = get_target('STM32H743VI')
SRAM4, CAPACITY, WINDOW = 0x38000000, 2048, 65536
MARKER = 0x600D00C8


def program(original):
    text = read_source(original)[0]
    pinned = plan([original],[text])
    fixed, _ = apply_project([preprocess(text,str(original))],[original],[pinned],TARGET.name)[0]
    declarations = re.findall(r"I2C4BDMA(?:Tx|Rx)Storage: array[^;]+; section '\.apc\.sram_d3';",fixed)
    assert len(declarations)==2 and 'I2C4DMATxBufAddr' not in fixed and 'I2C4DMARxBufAddr' not in fixed
    copy_start = fixed.index('procedure I2C4CopyToTx')
    copy_end = fixed.index('// BDMA',copy_start)
    registers = re.findall(r'BDMA_CMAR[23] := System\.PtrUInt\(@I2C4BDMA(?:Tx|Rx)Storage\[0\]\);',fixed)
    assert len(registers)==6
    return f"""program {NAME};
const I2C4DMABufLength={CAPACITY};
var {' '.join(declarations)}
var I2C4WorkCnt:DWord;
    I2C4TxSrc:^Byte; I2C4TxDst:^Byte; I2C4RxSrc:^Byte; I2C4RxDst:^Byte;
    BufferIn,BufferOut:array[0..1] of Byte;
    BDMA_CMAR2, BDMA_CMAR3:DWord;
    Results:array[0..3] of DWord;
{fixed[copy_start:copy_end]}
begin
  BufferIn[0]:=17; BufferIn[1]:=29;
  I2C4BDMARxStorage[0]:=81; I2C4BDMARxStorage[1]:=100;
  I2C4CopyToTx(@BufferIn[0],2,2046);
  I2C4CopyFromRx(@BufferOut[0],2);
  {' '.join(registers[:2])}
  Results[0]:=BDMA_CMAR2; Results[1]:=BDMA_CMAR3;
  Results[2]:=BufferOut[0]+256*BufferOut[1];
  Results[3]:={MARKER};
  while true do;
end.
"""


def verify(out, built):
    assert [(r['address'],r['bytes']) for r in built['additionalRam']]==[(SRAM4,2*CAPACITY)]
    symbols = read_symbols(out / (NAME + '.symbols.txt'))

    def locate(name):
        return next(v for k,v in symbols.items() if k.endswith('_$$_'+name))

    tx, rx = locate('I2C4BDMATXSTORAGE'), locate('I2C4BDMARXSTORAGE')
    assert set((tx,rx))=={SRAM4,SRAM4+CAPACITY}
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address,size in ((TARGET.flash_base,TARGET.flash_bytes),(TARGET.ram_base,TARGET.ram_bytes),
                         (SRAM4,WINDOW),(0xE000E000,0x2000)):
        cpu.mem_map(address,size)
    cpu.mem_write(SRAM4,b'\xa5'*WINDOW)
    blob = (out / (NAME + '.bin')).read_bytes()
    cpu.mem_write(TARGET.flash_base,blob)
    stack, reset = struct.unpack_from('<II',blob)
    cpu.reg_write(UC_ARM_REG_SP,stack)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    done = []
    writes = []
    result_address = locate('RESULTS')
    marker = result_address+12

    def observe(machine,_operation,address,width,value,_):
        if SRAM4<=address<SRAM4+WINDOW:
            writes.append((address,width,value))
        if address==marker and value==MARKER:
            done.append(value)
            machine.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_WRITE,observe)
    cpu.emu_start(reset,0,count=400000)
    assert done==[MARKER]
    expected_clear = [(SRAM4+i,4,0) for i in range(0,2*CAPACITY,4)]
    assert writes==expected_clear+[(rx,1,81),(rx+1,1,100),(tx+2046,1,17),(tx+2047,1,29)], writes[-8:]
    assert struct.unpack('<III',cpu.mem_read(result_address,12))==(rx,tx,81+256*100)
    assert bytes(cpu.mem_read(SRAM4+2*CAPACITY,1))==b'\xa5'
    return {'tx':tx,'rx':rx,'zeroedBytes':2*CAPACITY,'sha256':built['sha256']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    args = parser.parse_args()
    WORK.mkdir(parents=True,exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(program(args.source.resolve()).replace('\r\n','\n').replace('\n','\r\n').encode('ascii'))
    results = {}
    for profile in ('debug','release'):
        out = WORK / profile
        results[profile] = verify(out,apc.build(source,[],out,profile,target=TARGET.name))
        print(profile,'SRAM4 bases, reset writes and byte copies verified')
    (WORK / 'results.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
