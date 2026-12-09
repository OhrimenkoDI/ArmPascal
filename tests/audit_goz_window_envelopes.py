"""Check the native and ARM GOZ-Window envelope bytes at SendBufUDPDMA."""

import argparse
import binascii
import json
from pathlib import Path
import random
import re
import struct

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP)

from audit_goz_f767_uart2_rx_dma import BIN_SHA256, LISTING, REFERENCE, ROOT
from audit_goz_window_clock import LISTING_SHA256, PROJECT
from compat.corpus import sha, verify_snapshot
from run_f767_goz_uart import EXIT, SP, build_machine, read_symbols


WORK = ROOT/'build/f767-window-envelopes'
BASELINE = ROOT/'build/f767-window-tcp-control/release/candidate'
BASELINE_SHA = 'f46f51f7c43baf5247d981f10c2209fb417b11a91a5d2193d2625b9094b91cd1'
SOURCE = PROJECT/'Ethernet/uEtherFun.mpas'
SOURCE_SHA = 'e19d47ba5a2c3bea9c22d24da91a32a2d377ab619447ca678ec33c731a0fbed7'
BUFFER_CAPACITY = 6001
HEAD = 0x20070000
PAYLOAD = 0x20071000
UNMAPPED = 0xDEADF000
MAINVAR, MAINVAR_SIZE = 0x2000F000, 240
SYMBOLS = {'hex': 'SendBufHeadCRC32', 'binary': 'SendBufHeadCRC32bin',
           'send': 'SendBufUDPDMA', 'state': 'SendStateB'}


def cases():
    rng = random.Random(0x10DB7)
    yield 'empty', b'\0', b''
    yield 'empty-header', b'\0TAIL', b'\0\x01\xff'
    yield 'empty-payload', b'VER=\0', b''
    yield 'embedded-nul', b'MSG\0TAIL', b'\xfe\0\xff\x13\x2a'
    yield 'all-bytes', b'STB\0', bytes(range(256))
    for i, size in enumerate((1, 2, 3, 5, 6, 8, 15, 16, 31, 32, 63, 64, 128, 239, 240, 241, 1500)):
        prefix = rng.randbytes(i)
        yield f'random-{i}', prefix + b'\0', rng.randbytes(size)


def model(mode, header, payload):
    head = header.split(b'\0',1)[0]
    content = payload.hex().upper().encode('ascii') if mode=='hex' else payload
    body = head + content + b'*'
    digest = f'{binascii.crc32(body):08X}'.encode('ascii')
    wire = b'@' + body + digest + b'\r'
    assert len(wire) <= BUFFER_CAPACITY
    return wire, digest + b'\0'


def native_targets(binary):
    assert sha(REFERENCE)==BIN_SHA256 and sha(LISTING)==LISTING_SHA256
    listing = LISTING.read_text(encoding='cp1251')
    targets = {}
    for mode,symbol in SYMBOLS.items():
        native_name = ('uEtherFun_' if mode=='binary' else '_') + symbol
        match = re.search(rf'^{native_name}:\s*\n.*?^(0x[0-9A-Fa-f]+)',listing,re.M|re.S)
        targets[mode] = int(match[1],16)
    for literals in (0x03C4, 0x0590):
        buffer,table,crc = struct.unpack_from('<III',binary,literals)
        assert (buffer,table,crc)==(0x2000A98C,0x08008F60,0x2000C0FD)
    assert re.search(r'^0x2000A98C\s+\[6001\]\s+uEtherFun_SendUDPBuf\s*$', listing, re.M)
    assert re.search(r'^0x2000F000\s+\[240\]\s+_MainVar\s*$', listing, re.M)
    assert struct.unpack_from('<I',binary,0x1670)[0]==MAINVAR
    return {**targets, 'buffer': buffer, 'crc': crc}


def arm_targets(folder):
    symbols = read_symbols(folder/'GOZWindow.symbols.txt')
    def lookup(prefix):
        address, = (value for name,value in symbols.items() if name.startswith(prefix))
        return address
    routines = {mode:lookup(f'UETHERFUN_$$_{name.upper()}$' if mode!='state' else 'UETHERFUN_$$_SENDSTATEB')
                for mode,name in SYMBOLS.items()}
    return symbols, {**routines, 'buffer': symbols['U_$UETHERFUN_$$_SENDUDPBUF'],
                     'crc': symbols['U_$UCRC32_$$_STCRC32T2']}


def run_one(image, symbols, targets, mode, header, data, *, state=False):
    cpu = build_machine(image, symbols)
    buffer, crc = targets['buffer'], targets['crc']
    wire, expected_crc = model(mode,header,data)
    cpu.mem_write(HEAD,header)
    data_address = MAINVAR if state else PAYLOAD
    if data:
        cpu.mem_write(data_address,data)
    pointer = PAYLOAD if data else UNMAPPED
    cpu.mem_write(buffer,b'\xa5'*BUFFER_CAPACITY)
    cpu.mem_write(crc,b'\x6c'*9)
    guards = {addr for addr in (buffer-1,buffer+BUFFER_CAPACITY,crc-1,crc+9)
              if not (buffer<=addr<buffer+BUFFER_CAPACITY or crc<=addr<crc+9)}
    for address in guards:
        cpu.mem_write(address,b'\xcd')
    cpu.reg_write(UC_ARM_REG_R0,HEAD)
    if state:
        assert mode=='binary' and len(data)==MAINVAR_SIZE and header==b'STB\0'
    elif symbols is None:
        cpu.reg_write(UC_ARM_REG_R1,pointer)
        cpu.reg_write(UC_ARM_REG_R2,len(data))
    else:
        # FPC passes the upper bound of a VAR open array in R1.
        cpu.reg_write(UC_ARM_REG_R1,len(header)-1)
        cpu.reg_write(UC_ARM_REG_R2,pointer)
        cpu.reg_write(UC_ARM_REG_R3,len(data))
    handed_off = []
    writes = []
    count = 0

    def instruction(core,address,_size,_user):
        nonlocal count
        count += 1
        if address==targets['send']:
            assert core.reg_read(UC_ARM_REG_R0)==buffer
            length = core.reg_read(UC_ARM_REG_R1)
            assert length==len(wire), (mode,len(header),len(data),length,len(wire))
            handed_off.append(bytes(core.mem_read(buffer,length)))
            core.reg_write(UC_ARM_REG_PC,core.reg_read(UC_ARM_REG_LR))

    def buffer_write(_core,_op,address,width,value,_user):
        writes.append((address-buffer,width,value))

    def input_read(_core,_op,address,width,_value,_user):
        first_nul = header.index(0)
        if address<PAYLOAD:
            assert address+width<=HEAD+first_nul+1
        else:
            assert address+width<=PAYLOAD+len(data)

    cpu.hook_add(UC_HOOK_CODE,instruction)
    cpu.hook_add(UC_HOOK_MEM_WRITE,buffer_write,begin=buffer,end=buffer+BUFFER_CAPACITY-1)
    cpu.hook_add(UC_HOOK_MEM_READ,input_read,begin=HEAD,end=PAYLOAD+BUFFER_CAPACITY)
    cpu.emu_start(targets['state' if state else mode]|1,EXIT,count=300000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT and cpu.reg_read(UC_ARM_REG_SP)==SP
    first_frame = handed_off[0][:20].hex() if handed_off else None
    assert handed_off==[wire], (mode,header,len(data),first_frame,wire[:20].hex())
    assert writes==[(offset,1,value) for offset,value in enumerate(wire)]
    assert bytes(cpu.mem_read(buffer,BUFFER_CAPACITY))==wire+b'\xa5'*(BUFFER_CAPACITY-len(wire))
    assert bytes(cpu.mem_read(crc,9))==expected_crc
    assert all(bytes(cpu.mem_read(address,1))==b'\xcd' for address in guards)
    assert bytes(cpu.mem_read(HEAD,len(header)))==header
    assert not data or bytes(cpu.mem_read(data_address,len(data)))==data
    return {'wire': wire.hex(), 'crc': expected_crc.hex(), 'length': len(wire), 'instructions': count}


def run_cases(image,symbols,targets):
    rows = {}
    for mode in ('hex','binary'):
        samples = list(cases())
        if mode=='hex':
            samples += [('max-buffer',b'AB\0',bytes(range(256))*11+bytes(range(178)))]
        else:
            samples += [('max-buffer',b'\0',bytes(range(256))*23+bytes(range(102)))]
        for name,head,payload in samples:
            rows[f'{mode}:{name}'] = run_one(image,symbols,targets,mode,head,payload)
    assert all(rows[f'{mode}:max-buffer']['length']==BUFFER_CAPACITY for mode in ('hex','binary'))
    for name,payload in (('zeros',bytes(MAINVAR_SIZE)),('all-patterns',bytes(range(MAINVAR_SIZE)))):
        rows[f'state:{name}'] = run_one(image,symbols,targets,'binary',b'STB\0',payload,state=True)
    return rows


def functional(rows):
    return {name:{key:value for key,value in row.items() if key!='instructions'}
            for name,row in rows.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifact',type=Path,default=BASELINE)
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    assert sha(SOURCE)==SOURCE_SHA
    native = REFERENCE.read_bytes()
    baseline = args.artifact/'GOZWindow.bin'
    assert sha(baseline)==BASELINE_SHA
    archive = run_cases(native,None,native_targets(native))
    symbols,targets = arm_targets(args.artifact)
    arm = run_cases(baseline.read_bytes(),symbols,targets)
    assert functional(archive)==functional(arm)
    WORK.mkdir(parents=True,exist_ok=True)
    (WORK/'oracle.json').write_text(json.dumps({'mparm': archive, 'arm': arm},indent=2)+'\n',encoding='utf-8')
    assert snapshot==verify_snapshot(PROJECT)
    print(len(arm),'GOZ-Window envelopes and CRC strings match mPARM and the model')


if __name__=='__main__':
    main()
