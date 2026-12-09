"""Trace CRC32 input lengths in archived mPARM and ARM Pascal GOZ-Window."""

import argparse
import binascii
import json
from pathlib import Path
import random
import re

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP

from audit_goz_f767_uart2_rx_dma import BIN_SHA256, LISTING, REFERENCE, ROOT
from audit_goz_window_clock import LISTING_SHA256, PROJECT
from compat.corpus import sha, verify_snapshot
from run_f767_goz_uart import EXIT, SP, build_machine, read_symbols, store


WORK = ROOT/'build/f767-window-input-crc'
BASELINE = ROOT/'build/goz-window-arm-compact-size-tcp-control-envelope-crc/release'
BASELINE_SHA = '0130b9910c040c6e51e89ddd852084ba373c4375830a5db4d6a8861c27aa6046'
SOURCE = PROJECT/'Libs/uCRC32.mpas'
SOURCE_SHA = '20de24770c9354cc3edd92c396b60ca86485c88b85fa55c771f5929c593597d6'
DATA = 0x20070000
OUTPUT = 0x20071000
UNMAPPED = 0xDEADF000


def native_targets():
    assert sha(REFERENCE)==BIN_SHA256 and sha(LISTING)==LISTING_SHA256
    listing = LISTING.read_text(encoding='cp1251')
    addresses = []
    for name in ('_CalcCRC32st','_CalcCRC32'):
        match = re.search(rf'^{name}:\s*\n.*?^(0x[0-9A-Fa-f]+)',listing,re.M|re.S)
        addresses.append(int(match[1],16))
    assert addresses==[0x08001A2C,0x0800092C]
    return tuple(addresses)


def arm_targets(folder):
    symbols = read_symbols(folder/'GOZWindow.symbols.txt')
    entry, = (value for name,value in symbols.items() if name.startswith('UCRC32_$$_CALCCRC32ST$'))
    return symbols,(entry,symbols.get('UCRC32_$$_CALCCRC32$BYTE$LONGWORD'))


def execute(image,symbols,targets,data,count,enabled):
    cpu = build_machine(image,symbols)
    entry,step = targets
    pointer = DATA if count and enabled else UNMAPPED
    cpu.mem_write(DATA,data)
    cpu.mem_write(OUTPUT-1,b'\xa5'*11)
    cpu.reg_write(UC_ARM_REG_R0,pointer)
    flag = 0xFFFFFFFF if enabled else 0
    if symbols is None:
        cpu.reg_write(UC_ARM_REG_R1,OUTPUT)
        cpu.reg_write(UC_ARM_REG_R2,count)
        cpu.reg_write(UC_ARM_REG_R3,flag)
    else:
        # FPC passes each open-array upper bound after its pointer.
        cpu.reg_write(UC_ARM_REG_R1,len(data)-1)
        cpu.reg_write(UC_ARM_REG_R2,OUTPUT)
        cpu.reg_write(UC_ARM_REG_R3,8)
        store(cpu,SP,count)
        store(cpu,SP+4,flag)
    reads,writes = [],[]
    instructions = calls = 0

    def instruction(core,address,_size,_user):
        nonlocal instructions,calls
        instructions += 1
        if address==step:
            calls += 1

    def read(_core,_op,address,width,_value,_user):
        reads.append((address-DATA,width))

    def write(_core,_op,address,width,value,_user):
        writes.append((address-OUTPUT,width,value))

    cpu.hook_add(UC_HOOK_CODE,instruction)
    cpu.hook_add(UC_HOOK_MEM_READ,read,begin=DATA,end=DATA+len(data))
    cpu.hook_add(UC_HOOK_MEM_WRITE,write,begin=OUTPUT-1,end=OUTPUT+9)
    cpu.emu_start(entry|1,EXIT,count=30000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT and cpu.reg_read(UC_ARM_REG_SP)==SP
    assert bytes(cpu.mem_read(DATA,len(data)))==data
    length = len(reads)
    assert reads==[(i,1) for i in range(length)]
    checksum = binascii.crc32(data[:length]) if enabled else 0xFFFFFFFF
    answer = f'{checksum:08X}'.encode('ascii') + b'\0'
    assert bytes(cpu.mem_read(OUTPUT-1,11))==b'\xa5'+answer+b'\xa5', (count,enabled,length)
    assert writes==[(offset,1,value) for offset,value in enumerate(answer)], (count,enabled,writes)
    assert calls==(length if step is not None else 0)
    return {'crc':answer[:8].decode('ascii'),'reads':length,'calls':calls,'instructions':instructions}


def run_cases(image,symbols,targets):
    data = random.Random(0x32F767).randbytes(256)
    return {f'{int(flag)}:{count}':execute(image,symbols,targets,data,count,flag)
            for flag in (False,True) for count in range(256)}


def functional(rows):
    return {name:(row['crc'],row['reads']) for name,row in rows.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifact',type=Path,default=BASELINE)
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    assert sha(SOURCE)==SOURCE_SHA
    old = run_cases(REFERENCE.read_bytes(),None,native_targets())
    path = args.artifact/'GOZWindow.bin'
    assert sha(path)==BASELINE_SHA
    symbols,targets = arm_targets(args.artifact)
    arm = run_cases(path.read_bytes(),symbols,targets)
    different = [key for key,value in functional(old).items() if value!=functional(arm)[key]]
    assert different==[f'1:{n}' for n in range(129,256)]
    for flag in (0,1):
        for count in range(256):
            key = f'{flag}:{count}'
            assert old[key]['reads']==(count if flag and count<129 else 0)
            assert arm[key]['reads']==(count if flag else 0)
    WORK.mkdir(parents=True,exist_ok=True)
    result = {'mparmSha256':BIN_SHA256,'armSha256':BASELINE_SHA,'sourceSha256':SOURCE_SHA,
              'mparm':old,'arm':arm,'different':different}
    (WORK/'oracle.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    assert snapshot==verify_snapshot(PROJECT)
    print(len(arm),'cases per artifact,',len(different),'differences,',
          'CRC and reads at 0/128/129/255:',[(n,old[f'1:{n}'],arm[f'1:{n}']) for n in (0,128,129,255)])


if __name__=='__main__':
    main()
