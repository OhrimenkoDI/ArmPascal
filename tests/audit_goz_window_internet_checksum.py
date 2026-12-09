"""Trace the Internet checksum helper in pinned GOZ-Window machines."""

import argparse
import json
from pathlib import Path
import random
import re
import struct

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP

from audit_goz_f767_uart2_rx_dma import BIN_SHA256, LISTING, REFERENCE, ROOT
from audit_goz_window_clock import LISTING_SHA256, PROJECT
from audit_goz_window_tcp_control import DRIVER, SOURCE_SHA
from compat.corpus import sha, verify_snapshot
from run_f767_goz_uart import EXIT, SP, build_machine, read_symbols


WORK = ROOT/'build/f767-window-internet-checksum'
BASELINE = ROOT/'build/goz-window-arm-compact-size-tcp-control-envelope-crc-input-crc/release'
BASELINE_SHA = 'e11774e6ca3859d56a508392710a8908a2898b67068488bbaeb60ea30e400ad3'
CAPACITY = 1025
BUFFER = 0x20070000
SUM = 0x20071000
UNMAPPED = 0xDEADF000


def native_target():
    assert sha(REFERENCE)==BIN_SHA256 and sha(LISTING)==LISTING_SHA256
    listing = LISTING.read_text(encoding='cp1251')
    match = re.search(r'^Drv_Ethernet_checksum:\s*\n.*?^(0x[0-9A-Fa-f]+)',listing,re.M|re.S)
    assert int(match[1],16)==0x08000D28
    return int(match[1],16)


def arm_target(folder):
    symbols = read_symbols(folder/'GOZWindow.symbols.txt')
    return symbols,symbols['DRV_ETHERNET_$$_CHECKSUM$PBYTE$WORD$WORD']


def oracle(data,seed):
    if len(data)%2:
        data += b'\0'
    total = seed+sum(struct.unpack(f'>{len(data)//2}H',data))
    while total>65535:
        total = (total & 65535)+(total>>16)
    return total


def execute(image,symbols,start,data,length,seed,base_offset=0,alias=None):
    cpu = build_machine(image,symbols)
    buffer = BUFFER+base_offset
    output = SUM if alias is None else buffer+alias
    cpu.mem_write(buffer-1,b'\xa5'+data+b'\xa5')
    if alias is None:
        cpu.mem_write(output-1,b'\xc3\0\0\x3c')
    cpu.mem_write(output,struct.pack('<H',seed))
    before = bytes(cpu.mem_read(buffer-1,len(data)+2))
    expected = oracle(before[1:1+length],seed)
    accesses = []
    count = 0

    def instruction(_core,_address,_width,_user):
        nonlocal count
        count += 1

    def memory(core,op,address,width,value,_user):
        reading = op==UC_MEM_READ
        if reading:
            value = int.from_bytes(core.mem_read(address,width),'little')
        accesses.append((reading,address,width,value))

    cpu.hook_add(UC_HOOK_CODE,instruction)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=buffer-1,end=buffer+len(data))
    if alias is None:
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=output-1,end=output+2)
    cpu.reg_write(UC_ARM_REG_R0,buffer if length else UNMAPPED)
    cpu.reg_write(UC_ARM_REG_R1,length)
    cpu.reg_write(UC_ARM_REG_R2,output)
    cpu.emu_start(start|1,EXIT,count=30000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT and cpu.reg_read(UC_ARM_REG_SP)==SP
    expected_accesses = [(True,output,2,seed),
                         *((True,buffer+i,1,x) for i,x in enumerate(before[1:1+length])),
                         (False,output,2,expected)]
    assert accesses==expected_accesses,(length,seed,base_offset,alias)
    if alias is None:
        assert bytes(cpu.mem_read(output-1,4))==b'\xc3'+struct.pack('<H',expected)+b'\x3c'
    else:
        before = before[:alias+1]+struct.pack('<H',expected)+before[alias+3:]
    assert bytes(cpu.mem_read(buffer-1,len(data)+2))==before
    return {'size':length,'seed':seed,'bufferOffset':base_offset,'sumAlias':alias,
            'sum':expected,'reads':length,'instructions':count}


def run_cases(image,symbols,entry):
    rng = random.Random(0xF76716)
    data = rng.randbytes(CAPACITY)
    rows = [execute(image,symbols,entry,data,n,(0,1,0x8000,0xFFFF)[n%4],n%4)
            for n in (*range(65), 127, 128, 129, 511, 512, 513, 1023, 1024, 1025)]
    for n in (0, 1, 2, 12, 20, 33, 1025):
        rows.append(execute(image,symbols,entry,b'\xff'*CAPACITY,n,0xFFFF))
    for n in (1, 2, 3, 12, 20, 1024, 1025):
        rows.append(execute(image,symbols,entry,data,n,0x90A9,alias=2))
    return rows


def functional(rows):
    return [{key:value for key,value in row.items() if key!='instructions'} for row in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifact',type=Path,default=BASELINE)
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    assert sha(DRIVER)==SOURCE_SHA
    native = run_cases(REFERENCE.read_bytes(),None,native_target())
    image = args.artifact/'GOZWindow.bin'
    assert sha(image)==BASELINE_SHA
    symbols,entry = arm_target(args.artifact)
    arm = run_cases(image.read_bytes(),symbols,entry)
    assert functional(native)==functional(arm)
    assert snapshot==verify_snapshot(PROJECT)
    WORK.mkdir(parents=True,exist_ok=True)
    (WORK/'oracle.json').write_text(json.dumps({'mparm':native,'arm':arm},indent=2)+'\n',encoding='utf-8')
    print(len(arm),'Internet checksum cases, exact reads and writes match archive and model')


if __name__=='__main__':
    main()
