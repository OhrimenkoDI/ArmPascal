"""Verify exact startup bytes and USART2 RX DMA register writes on F767 ARM binaries."""

import json
import struct

from audit_goz_f767_uart2_rx_dma import CLOCK, CR5, FCR5, FLASH, M0AR5, NDTR5, PAR5, USART_RDR
import apc
from compat.absolute_ram import WINDOW_END as MAINVAR_END, WINDOW_START as MAINVAR_START
from compat.uart2_rx_dma_f767 import BYTES, LIBRARY, TARGET, WINDOW_START, WINDOW_END
from test_f767_uart2_rx_dma import UNIT
from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


WORK = apc.ROOT / 'build/f767-uart2-rx-dma'
MARKER = 0x600D0077
EXPECTED = [0,0,124,0,0,128,0,0]
PREPARED = {CLOCK:0x00300000,CR5:0x08030510,PAR5:USART_RDR,FCR5:0,NDTR5:0xFFFF007C}
REJECTIONS = {'enabled': {CR5:PREPARED[CR5] | 1}, 'clock': {CLOCK:0}, 'width': {CR5:PREPARED[CR5] | 0x800},
              'request': {CR5:PREPARED[CR5] ^ 0x08000000}, 'peripheral': {PAR5:0x40004428}, 'fifo': {FCR5:4}}


def fixtures():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    program = f'''program Uart2RxDmaProbe;
uses uUSART2DMA;
type TMainBlock=record
  First:DWord;
  Middle:array[0..57] of DWord;
  Last:DWord;
end;
var Results:array[0..{len(EXPECTED)}] of DWord;
    MainBlock:TMainBlock; absolute $2000F000;
begin
  Results[0]:=Byte(UART2ResiveBuf[0]);
  Results[1]:=Byte(UART2ResiveBuf[129]);
  Results[2]:=RxRemaining;
  UART2StrBuf:=23;
  UART2EndBuf:=19;
  USART2DMAinit;
  Results[3]:=UART2StrBuf;
  Results[4]:=UART2EndBuf;
  Results[5]:=RxRemaining;
  Results[6]:=MainBlock.First;
  Results[7]:=MainBlock.Last;
  Results[{len(EXPECTED)}]:=${MARKER:08X};
  while true do;
end.
'''
    entry, unit = inputs / 'Uart2RxDmaProbe.mpas', inputs / 'uUSART2DMA.mpas'
    for path,body in ((entry,program),(unit,UNIT)):
        path.write_bytes(body.replace('\n','\r\n').encode('ascii'))
    return entry,unit


def execute(out, name, overrides, *, corrupt_destination=False):
    image = (out/(name+'.bin')).read_bytes()
    symbols = {parts[2]:int(parts[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines()
               if len(parts:=line.split())==3}
    def find(variable):
        address,= (value for label,value in symbols.items() if label.endswith('_$$_'+variable))
        return address
    result,first,last = (find(name) for name in ('RESULTS','UART2STRBUF','UART2ENDBUF'))

    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base,size in ((FLASH,0x200000),(0x20000000,0x80000),(0x40000000,0x30000),(0xE000E000,0x2000)):
        cpu.mem_map(base,size)
    cpu.mem_write(FLASH,image)
    cpu.mem_write(WINDOW_START-1,b'\xa5'*(BYTES+2))
    cpu.mem_write(MAINVAR_START-1,b'\x5a'*(MAINVAR_END-MAINVAR_START+2))
    for address,value in (PREPARED | overrides).items():
        cpu.mem_write(address,struct.pack('<I',value))
    sp,reset = struct.unpack_from('<II',image)
    cpu.reg_write(UC_ARM_REG_SP,sp)
    cpu.reg_write(UC_ARM_REG_XPSR,1 << 24)
    halted,completed,clears,record_clears,writes = [],[],[],[],[]

    def code(uc,address,_size,_user):
        if address==symbols['_haltproc']:
            halted.append(True)
            uc.emu_stop()

    def store(uc,_access,address,width,value,_user):
        if address==result+len(EXPECTED)*4 and value==MARKER:
            completed.append(True)
            uc.emu_stop()
        if WINDOW_START-1<=address<=WINDOW_END:
            clears.append((address,width,value))
        if MAINVAR_START-1<=address<=MAINVAR_END:
            record_clears.append((address,width,value))
        if address in (CR5,M0AR5,NDTR5,first,last):
            writes.append((address,width,value))
        if corrupt_destination and address==last and value==0 and (M0AR5,4,WINDOW_START) in writes:
            uc.mem_write(M0AR5,struct.pack('<I',WINDOW_END))

    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_WRITE,store)
    cpu.emu_start(reset,0,count=20000)
    assert clears==[(a,1,0) for a in range(WINDOW_START,WINDOW_END)],clears
    assert record_clears==[(a,4,0) for a in range(MAINVAR_START,MAINVAR_END,4)],record_clears
    assert cpu.mem_read(WINDOW_START-1,BYTES+2)==b'\xa5'+bytes(BYTES)+b'\xa5'
    assert cpu.mem_read(MAINVAR_START-1,MAINVAR_END-MAINVAR_START+2)==b'\x5a'+bytes(MAINVAR_END-MAINVAR_START)+b'\x5a'
    if overrides or corrupt_destination:
        assert halted and not completed,(overrides,writes)
        mmio = [write for write in writes if write[0] in (CR5,M0AR5,NDTR5)]
        assert mmio==([(M0AR5,4,WINDOW_START),(NDTR5,4,128)] if corrupt_destination else []),mmio
        return {'halted':True,'mmioWrites':mmio}
    assert completed and not halted,writes
    assert writes[-5:]==[(M0AR5,4,WINDOW_START),(NDTR5,4,128),(first,1,0),(last,1,0),(CR5,4,0x08030511)],writes
    values = list(struct.unpack('<'+'I'*len(EXPECTED),cpu.mem_read(result,4*len(EXPECTED))))
    assert values==EXPECTED,values
    return {'values':values,'zeroWrites':len(clears),'recordZeroWrites':len(record_clears),'orderedWrites':writes[-5:]}


def main():
    entry,unit = fixtures()
    report = {'target':TARGET,'hardwareTested':False,'profiles':{}}
    for profile in ('debug','release'):
        out = WORK / profile
        built = apc.build(entry,[unit],out,profile,target=TARGET,libraries=(LIBRARY,))
        assert built['fixedUART2RxDMABuffer']=={'address':WINDOW_START,'bytes':BYTES,'transferBytes':128}
        assert built['fixedDTCMRecord']=={'address':MAINVAR_START,'bytes':MAINVAR_END-MAINVAR_START}
        positive = execute(out,entry.stem,{})
        rejected = {label:execute(out,entry.stem,overrides) for label,overrides in REJECTIONS.items()}
        rejected['destination-readback'] = execute(out,entry.stem,{},corrupt_destination=True)
        report['profiles'][profile] = {**positive,'binSha256':built['sha256'],'rejected':rejected}
    (apc.ROOT/'reports/f767-uart2-rx-dma-probe.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
