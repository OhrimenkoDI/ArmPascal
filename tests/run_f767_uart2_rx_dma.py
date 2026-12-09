"""Verify exact startup bytes and USART2 RX DMA register writes on F767 ARM binaries."""

import argparse
import json
import re
import struct
from unittest.mock import patch

from audit_goz_f767_uart2_rx_dma import CLOCK, CR5, FCR5, FLASH, M0AR5, NDTR5, PAR5, USART_RDR
import apc
from audit_shuttle_mainvar import LISTING as SHUTTLE_LISTING
from compat.absolute_ram import record_window
from compat import goz_shuttle_dtcm
from compat.uart2_rx_dma_f767 import LIBRARY, TARGET, buffer_layout
from run_f767_goz_uart import build_machine, store as seed_word
from run_goz_shuttle_timer_predicates import native
from test_f767_uart2_rx_dma import UNIT
from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


WORK = apc.ROOT / 'build/f767-uart2-rx-dma'
MARKER = 0x600D0077
INITIAL_COUNT = 124
PREPARED = {CLOCK:0x00300000,CR5:0x08030510,PAR5:USART_RDR,FCR5:0,NDTR5:0xFFFF0000 | INITIAL_COUNT}
REJECTIONS = {'enabled': {CR5:PREPARED[CR5] | 1}, 'clock': {CLOCK:0}, 'width': {CR5:PREPARED[CR5] | 0x800},
              'request': {CR5:PREPARED[CR5] ^ 0x08000000}, 'peripheral': {PAR5:0x40004428}, 'fifo': {FCR5:4}}


def fixtures(work, dtcm_layout):
    _, byte_size, count = buffer_layout(dtcm_layout)
    record_start, record_end = record_window(dtcm_layout)
    middle = ((record_end-record_start)//4)-3
    inputs = work / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    program = f'''program Uart2RxDmaProbe;
uses uUSART2DMA;
type TMainBlock=record
  First:DWord;
  Middle:array[0..{middle}] of DWord;
  Last:DWord;
end;
var Results:array[0..8] of DWord;
    MainBlock:TMainBlock; absolute $2000F000;
begin
  Results[0]:=Byte(UART2ResiveBuf[0]);
  Results[1]:=Byte(UART2ResiveBuf[{byte_size-1}]);
  Results[2]:=RxRemaining;
  UART2StrBuf:=23;
  UART2EndBuf:=19;
  USART2DMAinit;
  Results[3]:=UART2StrBuf;
  Results[4]:=UART2EndBuf;
  Results[5]:=RxRemaining;
  Results[6]:=MainBlock.First;
  Results[7]:=MainBlock.Last;
  Results[8]:=${MARKER:08X};
  while true do;
end.
'''
    entry, unit = inputs / 'Uart2RxDmaProbe.mpas', inputs / 'uUSART2DMA.mpas'
    for path,body in ((entry,program),(unit,UNIT.replace('Buf=128;',f'Buf={count};'))):
        path.write_bytes(body.replace('\n','\r\n').encode('ascii'))
    return entry,unit


def execute(out, name, overrides, *, corrupt_destination=False, dtcm_layout=None):
    start, byte_size, count = buffer_layout(dtcm_layout)
    end = start+byte_size
    record_start, record_end = record_window(dtcm_layout)
    expected = [0,0,INITIAL_COUNT,0,0,count,0,0]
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
    cpu.mem_write(start-1,b'\xa5'*(byte_size+2))
    cpu.mem_write(record_start-1,b'\x5a'*(record_end-record_start+2))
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
        if address==result+len(expected)*4 and value==MARKER:
            completed.append(True)
            uc.emu_stop()
        if start-1<=address<=end:
            clears.append((address,width,value))
        if record_start-1<=address<=record_end:
            record_clears.append((address,width,value))
        if address in (CR5,M0AR5,NDTR5,first,last):
            writes.append((address,width,value))
        if corrupt_destination and address==last and value==0 and (M0AR5,4,start) in writes:
            uc.mem_write(M0AR5,struct.pack('<I',end))

    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_WRITE,store)
    cpu.emu_start(reset,0,count=20000)
    assert clears==[(a,1,0) for a in range(start,end)],clears
    assert record_clears==[(a,4,0) for a in range(record_start,record_end,4)],record_clears
    assert cpu.mem_read(start-1,byte_size+2)==b'\xa5'+bytes(byte_size)+b'\xa5'
    assert cpu.mem_read(record_start-1,record_end-record_start+2)==b'\x5a'+bytes(record_end-record_start)+b'\x5a'
    if overrides or corrupt_destination:
        assert halted and not completed,(overrides,writes)
        mmio = [write for write in writes if write[0] in (CR5,M0AR5,NDTR5)]
        assert mmio==([(M0AR5,4,start),(NDTR5,4,count)] if corrupt_destination else []),mmio
        return {'halted':True,'mmioWrites':mmio}
    assert completed and not halted,writes
    assert writes[-5:]==[(M0AR5,4,start),(NDTR5,4,count),(first,1,0),(last,1,0),(CR5,4,0x08030511)],writes
    values = list(struct.unpack('<'+'I'*len(expected),cpu.mem_read(result,4*len(expected))))
    assert values==expected,values
    return {'values':values,'zeroWrites':len(clears),'recordZeroWrites':len(record_clears),'orderedWrites':writes[-5:]}


def native_shuttle():
    """Execute the archived M0AR, count, byte-index resets and EN sequence."""
    blocks = {
        'before-pool':(0x08017CF8,0x08017D08,(0x08017D54,0x08017D58,0x08017D5C)),
        'after-pool':(0x08017D60,0x08017D74,(0x08017D7C,0x08017D80,0x08017D84)),
    }
    start, byte_size, count = buffer_layout('goz-shuttle')
    cpu = build_machine(native(blocks))
    (address, size), = re.findall(r'^(0x[0-9A-Fa-f]+)\s+\[(\d+)\]\s+_UART2ResiveBuf\s*$',
                                  SHUTTLE_LISTING.read_text(encoding='cp1251'), re.M)
    assert (int(address,16),int(size))==(start,byte_size)
    seed_word(cpu,CR5,PREPARED[CR5])
    indices = 0x2000EABF,0x2000EBC1
    trace = []

    def store(_cpu,_access,address,width,value,_user):
        trace.append((address,width,value))

    for address in (CR5,M0AR5,NDTR5,*indices):
        cpu.hook_add(UC_HOOK_MEM_WRITE,store,begin=address,end=address)
    cpu.emu_start(0x08017CF8|1,0x08017D74,count=200)
    assert trace==[(M0AR5,4,start),(NDTR5,4,count),
                   (indices[0],1,0),(indices[1],1,0),(CR5,4,0x08030511)],trace
    return trace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shuttle',action='store_true')
    args=parser.parse_args()
    dtcm_layout = 'goz-shuttle' if args.shuttle else None
    work = WORK.with_name(WORK.name+'-shuttle') if args.shuttle else WORK
    start, byte_size, count = buffer_layout(dtcm_layout)
    record_start, record_end = record_window(dtcm_layout)
    entry,unit = fixtures(work,dtcm_layout)
    report = {'target':TARGET,'hardwareTested':False,'profiles':{}}
    if args.shuttle:
        report['nativeWrites'] = native_shuttle()
    for profile in ('debug','release'):
        out = work / profile
        if args.shuttle:
            with patch.object(goz_shuttle_dtcm,'verify_project',return_value=str(entry)):
                built = apc.build(entry,[unit],out,profile,target=TARGET,libraries=(LIBRARY,),dtcm_layout=dtcm_layout)
        else:
            built = apc.build(entry,[unit],out,profile,target=TARGET,libraries=(LIBRARY,))
        assert built['fixedUART2RxDMABuffer']=={'address':start,'bytes':byte_size,'transferBytes':count}
        assert built['fixedDTCMRecord']=={'address':record_start,'bytes':record_end-record_start}
        positive = execute(out,entry.stem,{},dtcm_layout=dtcm_layout)
        rejected = {label:execute(out,entry.stem,overrides,dtcm_layout=dtcm_layout)
                    for label,overrides in REJECTIONS.items()}
        rejected['destination-readback'] = execute(out,entry.stem,{},corrupt_destination=True,dtcm_layout=dtcm_layout)
        report['profiles'][profile] = {**positive,'binSha256':built['sha256'],'rejected':rejected}
    name = 'f767-shuttle-uart2-rx-dma-probe.json' if args.shuttle else 'f767-uart2-rx-dma-probe.json'
    (apc.ROOT/'reports'/name).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
