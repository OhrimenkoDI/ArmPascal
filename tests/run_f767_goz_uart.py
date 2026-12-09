"""Compare GOZ-Window UART initialization and selected SFRs in actual ARM images."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import struct

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_XPSR,
                               UC_CPU_ARM_CORTEX_M7)


FLASH = 0x08000000
EXIT = FLASH + 0x1FFF0
SP = 0x2007FFF0
RCC = 0x40023800
DMA1 = 0x40026000
BASES = {2:0x40004400, 5:0x40005000}
PORTS = {2:((0x40020C00,5,7),(0x40020C00,6,7)),
         5:((0x40020800,12,8),(0x40020C00,2,8))}
DESCS = {2:'PD56',5:'PC12_PD2'}
REF_FUNCS = {2:0x08006940,5:0x0800713C}
REF_DESCS = {2:0x080095CC,5:0x08009560}
REF_CLOCKS = 0x08000D7C
REF_SHA = '8c86c51621dd6968481dc88dccd0e72e3882e563095d056e3862dded187e7570'
APB_HZ = 54_000_000


def native_br(clock, baud):
    scaled = (clock * 25) // (baud * 4)
    whole, remainder = divmod(scaled,100)
    return whole*16 + ((remainder*16+50)//100 & 15)


def read_symbols(path):
    return {p[2]:int(p[0],16) for line in path.read_text().splitlines() if len(p:=line.split())==3}


def build_machine(image, symbols=None):
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address,size in ((FLASH,0x20000),(0x20000000,0x80000),(0x40000000,0x30000),(0xE000E000,0x2000)):
        cpu.mem_map(address,size)
    cpu.mem_write(FLASH,image)
    if symbols:
        size=len(image)-(symbols['_etext']-FLASH)
        cpu.mem_write(symbols['_data'],image[-size:])
    cpu.reg_write(UC_ARM_REG_SP,SP)
    cpu.reg_write(UC_ARM_REG_LR,EXIT|1)
    cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    return cpu


def load(cpu, address):
    return struct.unpack('<I',cpu.mem_read(address,4))[0]


def store(cpu, address, value):
    cpu.mem_write(address,struct.pack('<I',value))


def audit_uart(image, symbols, uart, baud, pattern, invalid=None):
    cpu=build_machine(image,symbols)
    base=BASES[uart]
    pins=PORTS[uart]
    seed={base+offset:pattern for offset in (0,4,8,12)}
    for port,_,_ in pins:
        seed.update({port+offset:pattern for offset in (0,4,8,12,32,36)})
    seed.update({RCC+0x04:0x29403604,RCC+0x08:0x940A,
                 RCC+0x30:0x0E100001,RCC+0x40:0x401,RCC+0x90:0})
    for addr,data in seed.items():
        store(cpu,addr,data)
    word,parity=(4096,1024) if uart==2 else (0,0)
    if symbols is None:
        routine=REF_FUNCS[uart]
        descriptor=REF_DESCS[uart]
    else:
        routine,=(v for k,v in symbols.items() if f'_$$_UART{uart}_INIT_ADVANCED$' in k)
        descriptor=symbols[f'TC_$MIKROUARTF767_$$__GPIO_MODULE_UART{uart}_{DESCS[uart]}']
    if invalid=='descriptor':
        descriptor=0
    elif invalid=='baud':
        baud=0
    elif invalid=='kernel':
        store(cpu,RCC+0x90,1<<(2 if uart==2 else 8))
    store(cpu,SP,descriptor)
    for reg,value in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3),(baud,word,parity,0)):
        cpu.reg_write(reg,value)
    events=[]
    exits=[]

    def hook(core,address,width,_data):
        if symbols is None and address==REF_CLOCKS:
            result=core.reg_read(UC_ARM_REG_R0)
            for i,freq in enumerate((216_000_000,216_000_000,APB_HZ,108_000_000)):
                store(core,result+4*i,freq)
            core.reg_write(UC_ARM_REG_PC,core.reg_read(UC_ARM_REG_LR))
        elif symbols and address==symbols['SYSTEM_$$_HALT$LONGINT']:
            exits.append(core.reg_read(UC_ARM_REG_R0))
            core.emu_stop()

    def access(core,op,address,width,value,_data):
        assert width==4,(uart,address,width)
        events.append(('write' if op==UC_MEM_WRITE else 'read',address,
                       value if op==UC_MEM_WRITE else load(core,address)))
    cpu.hook_add(UC_HOOK_CODE,hook)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,access,begin=0x40000000,end=0x4002FFFF)
    cpu.emu_start(routine|1,EXIT,count=8000)
    writes=[row for row in events if row[0]=='write']
    if invalid:
        assert exits==[214] and not writes,(invalid,exits,writes)
        return
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT and not exits
    expected={base:13|word|parity,base+4:0,base+8:0,base+12:native_br(APB_HZ,baud) if symbols is None else
              (APB_HZ+baud//2)//baud,RCC+0x30:seed[RCC+0x30],
              RCC+0x40:seed[RCC+0x40] | (1<<(17 if uart==2 else 20))}
    for port,pin,af in pins:
        af_address=port+32+4*(pin//8)
        af_shift=(pin%8)*4
        expected[RCC+0x30] |= 1<<((port-0x40020000)//0x400)
        for address,clear,set_ in ((port,3<<(2*pin),2<<(2*pin)),(port+4,1<<pin,0),
                                  (port+8,3<<(2*pin),3<<(2*pin)),(port+12,3<<(2*pin),0),
                                  (af_address,15<<af_shift,af<<af_shift)):
            expected[address]=(expected.get(address,seed[address]) & ~clear)|set_
    actual={address:load(cpu,address) for address in expected}
    assert actual==expected,{hex(k):(hex(actual[k]),hex(v)) for k,v in expected.items() if actual[k]!=v}
    if symbols:
        assert writes[-4:]==[('write',a,v) for a,v in
                             ((base+4,0),(base+8,0),(base+12,expected[base+12]),(base,expected[base]))]
    return expected[base+12]


def check_irq(image,symbols):
    checked=0
    for vector,addr,mask in ((33,DMA1+12,1<<21),(63,DMA1+12,1<<27),
                             (41,0x40010010,1),(46,0x40000810,1)):
        for value in (0,0x80,0x81):
            cpu=build_machine(image,symbols)
            store(cpu,addr,value)
            events=[]
            def trace(core,op,address,width,written,_user):
                events.append((op==UC_MEM_WRITE,width,written if op==UC_MEM_WRITE else load(core,address)))
            cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,trace,begin=addr,end=addr+3)
            cpu.emu_start(symbols[f'APC_ISR_{vector}']|1,EXIT,count=500)
            assert cpu.reg_read(UC_ARM_REG_PC)==EXIT
            if vector in (33,63):
                assert events==[(True,4,mask)],events
            elif value & mask:
                assert events==[(False,4,value),(False,4,value),(True,4,value&~mask)],events
            else:
                assert events==[(False,4,value)],events
            checked+=1
    return checked


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native',type=Path)
    parser.add_argument('artifacts',type=Path,nargs='+')
    args=parser.parse_args()
    native=args.native.read_bytes()
    assert hashlib.sha256(native).hexdigest()==REF_SHA
    scenarios=list(itertools.product((2,5),(9600,57600,115200,54200,1_000_000),(0,0xBACD1234)))
    hardware={f'{u}-{b}-{p}':audit_uart(native,None,u,b,p) for u,b,p in scenarios}
    for path in args.artifacts:
        meta=json.loads((path/'build-result.json').read_bytes())
        name=Path(meta['elf']).stem
        image=(path/(name+'.bin')).read_bytes()
        symbols=read_symbols(path/(name+'.symbols.txt'))
        assert hashlib.sha256(image).hexdigest()==meta['sha256']
        results={f'{u}-{b}-{p}':audit_uart(image,symbols,u,b,p) for u,b,p in scenarios}
        for u,invalid in itertools.product((2,5),('descriptor','baud','kernel')):
            audit_uart(image,symbols,u,115200,0,invalid)
        interrupts=check_irq(image,symbols)
        print(json.dumps({'profile':meta['profile'],'sha256':meta['sha256'],
                          'uartCases':len(results),'rejected':6, 'interruptCases':interrupts,
                          'baudDivisorDifferences':{k:[hardware[k],v] for k,v in results.items() if hardware[k]!=v}}))


if __name__=='__main__':
    main()
