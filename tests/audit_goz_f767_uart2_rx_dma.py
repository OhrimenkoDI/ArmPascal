"""Trace the native F767 USART2 DMA setup from the pinned GOZ-Window BIN."""

import hashlib
import json
from pathlib import Path
import re
import struct

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ,
                     UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / 'build/goz-window-f767/reference/20261208T183919Z/GOZWindow.bin'
LISTING = ROOT / 'legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst'
BIN_SHA256 = '8c86c51621dd6968481dc88dccd0e72e3882e563095d056e3862dded187e7570'
FLASH = 0x08000000
START, STOP = 0x0800847E, 0x08008728
NVIC_CALL = 0x08008676
CLOCK, RCC_ENABLE = 0x40023830, 1 << 21
IFCR = 0x4002600C
CR5, NDTR5, PAR5, M0AR5, FCR5 = (0x40026088,0x4002608C,0x40026090,0x40026094,0x4002609C)
CR6, PAR6, FCR6 = (0x400260A0,0x400260A8,0x400260B4)
USART_RDR = 0x40004424


def native_trace(binary, indices):
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(FLASH,0x200000)
    cpu.mem_map(0x20000000,0x80000)
    cpu.mem_map(0x40000000,0x30000)
    cpu.mem_write(FLASH,binary)
    assert binary[NVIC_CALL-FLASH:NVIC_CALL-FLASH+4]==bytes.fromhex('f9f763f8')
    # This excerpt checks DMA and the serial configuration writes around it.
    # The independent NVIC library call is skipped in the emulator copy.
    cpu.mem_write(NVIC_CALL,bytes.fromhex('00bf00bf'))
    for address,value in [(CLOCK,0x00100000),(CR5,1),(CR6,1),(FCR5,4),(FCR6,4)]:
        cpu.mem_write(address,struct.pack('<I',value))
    cpu.reg_write(UC_ARM_REG_SP,0x2007FFF0)
    cpu.reg_write(UC_ARM_REG_XPSR,1 << 24)
    execution, accesses = [], []

    def code(_cpu,address,_width,_user):
        execution.append(address)

    def memory(uc,access,address,width,value,_user):
        reading = access==UC_MEM_READ
        if reading and address==IFCR:
            uc.mem_write(address,bytes(width))
        if address in indices or 0x40000000<=address<0x40030000:
            value = int.from_bytes(uc.mem_read(address,width),'little') if reading else value
            accesses.append({'pc':execution[-1],'address':address,'operation':'read' if reading else 'write',
                             'width':width,'value':value})

    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(START | 1,STOP,count=2048)
    assert execution[-1]==STOP-2, execution[-4:]
    return accesses


def main():
    binary = REFERENCE.read_bytes()
    assert hashlib.sha256(binary).hexdigest()==BIN_SHA256
    symbols = {name:(int(address,16),int(size)) for address,size,name in
               re.findall(r'^(0x[0-9A-Fa-f]+)\s+\[(\d+)\]\s+_(\w+)$',LISTING.read_text(encoding='cp1251'),re.M)}
    buffer,size = symbols['UART2ResiveBuf']
    indices = [symbols[name][0] for name in ('UART2StrBuf','UART2EndBuf')]
    assert (buffer,size)==(0x2000EC82,130)
    assert struct.unpack_from('<III',binary,0x8708)==(buffer,M0AR5,NDTR5)
    events = native_trace(binary,indices)
    writes = [(e['address'],e['value'],e['width']) for e in events if e['operation']=='write']
    assert writes[0]==(CLOCK,0x00100000 | RCC_ENABLE,4)
    assert writes[1:3]==[(CR6,0,4),(CR5,0,4)]
    assert (PAR5,USART_RDR,4) in writes and (FCR5,0,4) in writes
    assert writes[-5:]==[(M0AR5,buffer,4),(NDTR5,128,4),(indices[0],0,1),(indices[1],0,1),(CR5,0x08030511,4)]
    assert [value for address,value,_ in writes if address==IFCR]==[1 << 21,1 << 11]
    report = {'target':'STM32F767ZI','nativeBinSha256':BIN_SHA256,'listingSha256':hashlib.sha256(LISTING.read_bytes()).hexdigest(),
              'buffer':{'address':buffer,'bytes':size,'endExclusive':buffer+size,'dmaCount':128},
              'mode':{'controller':1,'stream':5,'channel':4,'direction':'peripheral to memory',
                      'peripheralBits':8,'memoryBits':8,'circular':True,'memoryIncrement':True},
              'start':START,'stop':STOP,'excludedCall':NVIC_CALL,'accesses':events,'hardwareTested':False}
    (ROOT/'reports/goz-window-uart2-rx-dma-native.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(f'{len(events)} accesses, M0AR={buffer:#010x}, NDTR=128, CR={writes[-1][1]:#010x}')


if __name__=='__main__':
    main()
