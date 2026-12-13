"""Verify the sixteen D2 DMA allocations from the RoketPas source graph."""

import argparse
import json
from pathlib import Path
import re
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.h7_uart_dma_registers import LIBRARY, REGISTERS as MMIO
from compat.preprocessor import preprocess
from compat.project import build_inputs,read_source
from compat.ram_sections import D2_CLOCK_REGISTER
from compat.roket_d2_dma import apply_project, plan, REGISTERS, ORIGIN, WINDOW, BUFFER_SIZE
from compat.targets import get_target
from run_f767_goz_uart import read_symbols


WORK = apc.ROOT / 'build/roket-d2-dma-buffers'
NAME = 'RoketD2DmaProbe'
TARGET = get_target('STM32H743VI')
MARKER = 0x600D00CC
TOTAL_BYTES = len(REGISTERS)*2*BUFFER_SIZE


def program(project):
    inputs,_,_,_ = build_inputs(project)
    sources = [read_source(path)[0] for path in inputs]
    selected = plan(inputs,sources)
    staged = apply_project([preprocess(source,str(path)) for path,source in zip(inputs,sources)],
                           inputs,[selected],TARGET.name)
    declarations, address_writes = [],{}
    for path,(fixed,_) in zip(inputs,staged):
        if path.stem.casefold() not in selected['modules']:
            continue
        declarations.extend(re.findall(r"\w+DMA(?:RX|TX)Storage: array[^;]+; section '\.apc\.sram_d2';",fixed))
        address_writes.update({m[0].lower():m[1] for m in re.findall(
            r'(DMA[12]_S[0-7]M0AR)\s*:=\s*System\.PtrUInt\(@(\w+)\[0\]\)\s*;',fixed,re.I)})
    assert len(declarations)==len(address_writes)==16
    uart4 = next(text for path,(text,_) in zip(inputs,staged) if path.stem.casefold()=='uuart4dma')
    pointers = re.findall(r'UART4(?:ResiveBuf|TxDst)\s*:=\s*@UART4DMA(?:RX|TX)Storage(?:\[0\])?\s*;',uart4)
    assert len(pointers)==2
    writes = '\n  '.join(f'{register} := System.PtrUInt(@{storage}[0]);' for register,storage in address_writes.items())
    source = f"""program {NAME};
var
  {chr(10).join(declarations)}
  UART4ResiveBuf: ^array[2048] of Char;
  UART4TxDst: ^Byte;
  Results: array[0..1] of DWord;
begin
  {writes}
  {' '.join(pointers)}
  UART4DMARXStorage[0] := 81;
  UART4TxDst^ := 17;
  Results[0] := Byte(UART4ResiveBuf^[0]);
  Results[1] := {MARKER};
  while true do;
end.
"""
    return source,address_writes


def verify(out, built, address_writes, *, check_offset=False):
    assert [(r['address'],r['bytes']) for r in built['additionalRam']]==[(ORIGIN,TOTAL_BYTES)]
    symbols = read_symbols(out / (NAME + '.symbols.txt'))

    def locate(name):
        return next(v for k,v in symbols.items() if k.endswith('_$$_'+name.upper()))

    expected_regs = {MMIO[reg]:locate(storage) for reg,storage in address_writes.items()}
    assert set(expected_regs.values())==set(range(ORIGIN,ORIGIN+TOTAL_BYTES,BUFFER_SIZE))
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address,size in ((TARGET.flash_base,TARGET.flash_bytes),(TARGET.ram_base,TARGET.ram_bytes),
                         (ORIGIN,WINDOW),(D2_CLOCK_REGISTER & ~0xFFF,0x1000),
                         (0x40020000,0x1000),(0xE000E000,0x2000)):
        cpu.mem_map(address,size)
    cpu.mem_write(ORIGIN,b'\xa5'*WINDOW)
    blob = (out / (NAME + '.bin')).read_bytes()
    cpu.mem_write(TARGET.flash_base,blob)
    stack, reset = struct.unpack_from('<II',blob)
    cpu.reg_write(UC_ARM_REG_SP,stack)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    done, clear, programmed = [],[],{}
    result = locate('RESULTS')

    def observe(machine,_operation,address,width,value,_):
        if ORIGIN<=address<ORIGIN+WINDOW:
            clear.append((address,width,value))
        if address in expected_regs:
            assert width==4 and address not in programmed
            programmed[address]=value
        if address==result+4 and value==MARKER:
            done.append(value)
            machine.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_WRITE,observe)
    cpu.emu_start(reset,0,count=450000)
    assert done==[MARKER] and programmed==expected_regs
    expected_clear = [(ORIGIN+i,4,0) for i in range(0,TOTAL_BYTES,4)]
    expected_clear += [(locate('UART4DMARXStorage'),1,81),(locate('UART4DMATXStorage'),1,17)]
    if check_offset:
        expected_clear.append((locate('UART7DMATXStorage')+2,1,93))
    assert clear==expected_clear,clear[-4:]
    assert struct.unpack('<I',cpu.mem_read(result,4))[0]==81
    assert bytes(cpu.mem_read(ORIGIN+TOTAL_BYTES,1))==b'\xa5'
    return {'bufferAddresses':expected_regs,'zeroedBytes':TOTAL_BYTES,'sha256':built['sha256']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project',type=Path)
    args = parser.parse_args()
    WORK.mkdir(parents=True,exist_ok=True)
    source = WORK / (NAME + '.mpas')
    text,registers = program(args.project.resolve())
    source.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    results = {}
    for profile in ('debug','release'):
        out = WORK / profile
        built = apc.build(source,[],out,profile,target=TARGET.name,libraries=(LIBRARY,))
        results[profile] = verify(out,built,registers)
        print(profile,'16 disjoint D2 buffers, M0AR stores and typed UART4 copies verified')
    (WORK / 'results.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
