"""Audit Trans485 prefix selection in the pinned mPARM and ARM Pascal images."""

import argparse
import collections
from dataclasses import dataclass
import json
from pathlib import Path
import re
import struct

from audit_goz_f767_uart2_rx_dma import BIN_SHA256, FLASH, LISTING, REFERENCE, ROOT
from audit_goz_window_clock import LISTING_SHA256, PROJECT
from compat.corpus import sha, verify_snapshot
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_XPSR,
                               UC_CPU_ARM_CORTEX_M7)


WORK = ROOT/'build/f767-window-trans485-prefix'
COMPACT = ROOT/'build/f767-window-startup-fp/comparison/release/compact'
ARM_SHA = 'd1530b62f1507166f66f9d5049e9bb620a25ce8e45cca34b8488021a13fabe12'
SOURCE = PROJECT/'uTranslate.mpas'
SOURCE_SHA = '00963e306777541f1e7bf304e8ab16abc5a9115347606684f54ae7fe7892e4cc'
GROUPS = ((b'EHLO!',),
          (b'GETSTS',b'GETLDP',b'GETMSG',b'RSTPRG',b'GETPRS',b'PRSTEP',b'PRGRUN',b'PRSTOP',b'GETVER',b'TMRRST'),
          (b'GETSTB',b'SETPRG',b'PRGOTO=',b'FRCOUT=',b'STOMSK=',b'CLOMSK=',b'STOUSR=',b'CLOUSR=',
           b'FRCINP=',b'STIMSK=',b'CLIMSK=',b'STIUSR=',b'CLIUSR='))
COMMANDS = sum(GROUPS,())
STOP = FLASH+0x1FFFE0
NATIVE_TRUE = 0xFFFFFFFF


@dataclass(frozen=True)
class BinaryScope:
    entry: int
    state: int
    length: int
    buffer: int
    copy: int
    crc: int
    crc_equal: int
    prefix: int
    native: bool


def native_scope(binary):
    assert sha(LISTING)==LISTING_SHA256 and sha(REFERENCE)==BIN_SHA256
    listing = LISTING.read_text(encoding='cp1251')
    def symbol(name):
        match = re.search(rf'^_{name}:\s*\n.*?^(0x[0-9A-Fa-f]+)',listing,re.M|re.S)
        return int(match[1],16)
    variables = struct.unpack_from('<III',binary,0x2C78)
    assert variables==(0x2000EC17,0x200200F0,0x2000EC68)
    state,buffer,length = variables
    return BinaryScope(symbol('Trans485'),state,length,buffer,symbol('Copy'),symbol('CalcCRC32st'),
                       symbol('TestAllStr'),symbol('TestFirstStr'),True)


def arm_scope(folder, *, compact=False):
    symbols = {parts[2]:int(parts[0],16) for line in (folder/'GOZWindow.symbols.txt').read_text(encoding='ascii').splitlines()
               if len(parts := line.split())==3}
    def find(prefix):
        values = [value for symbol,value in symbols.items() if symbol.startswith(prefix)]
        value, = values
        return value
    return BinaryScope(find('UTRANSLATE_$$_TRANS485$CHAR'),find('U_$UTRANSLATE_$$_STATE'),
                       find('U_$UTRANSLATE_$$_LENARH'),find('U_$UTRANSLATE_$$_ARH'),
                       find('ULIBPROC_$$_COPY$array_of_BYTE$array_of_BYTE$WORD$WORD'),
                       find('UCRC32_$$_CALCCRC32ST$'),find('ULIBPROC_$$_TESTALLSTR$'),
                       find('MIKROGOZWINDOWCOMMANDS_$$_GOZWINDOWCOMMAND$' if compact else
                            'ULIBPROC_$$_TESTFIRSTSTR$'),False)


def make_cases():
    # Treat command bytes as offline fixtures. No Ethernet/UART is used here.
    cases = {(width,command,True) for width in (0,4,7,13,14,15,16,20,255) for command in COMMANDS}
    for group,width in zip(GROUPS,(14,15,20)):
        for command in group:
            cases.add((width,command,False))
            for i, original in enumerate(command):
                for replacement in (0,0xFF,0x41 if original!=0x41 else 0x42):
                    cases.add((width,command[:i]+bytes((replacement,))+command[i+1:],True))
    return sorted(cases)


def model(length, buffer, crc_good):
    if not crc_good:
        return 'crc-error',()
    commands = GROUPS[0 if length==14 else 1 if length==15 else 2]
    visited = []
    for command in commands:
        visited.append(command.decode('ascii'))
        if buffer[:len(command)]==command:
            return command.decode('ascii'),tuple(visited)
    return 'none',tuple(visited)


def run_cases(binary, scope, cases, *, compact=False, measured=False):
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address,size in ((FLASH,0x200000),(0x20000000,0x80000),(0x40000000,0x30000)):
        cpu.mem_map(address,size)
    cpu.mem_write(FLASH,binary)
    compared = []
    result = []
    writes = []
    seen_crc = []
    prefix_return = None
    crc_good = False
    instructions = length = dispatch_calls = 0

    def skip(machine, returned=None):
        if returned is not None:
            machine.reg_write(UC_ARM_REG_R0,returned)
        machine.reg_write(UC_ARM_REG_PC,machine.reg_read(UC_ARM_REG_LR))

    def advance(machine,pc,_size,_user):
        nonlocal prefix_return, instructions, dispatch_calls
        instructions += 1
        if pc==prefix_return:
            prefix_return = None
            match = machine.reg_read(UC_ARM_REG_R0)
            if match:
                result.append(COMMANDS[match-1].decode('ascii') if compact else compared[-1])
                machine.emu_stop()
        if pc==STOP:
            result.append('none')
            assert machine.reg_read(UC_ARM_REG_R0)&0xFF==0xFF
            machine.emu_stop()
        elif pc==scope.copy:
            skip(machine)
        elif pc==scope.crc:
            if seen_crc:
                result.append('crc-error')
                machine.emu_stop()
            seen_crc.append(pc)
            skip(machine)
        elif pc==scope.crc_equal:
            answer = NATIVE_TRUE if scope.native else 1
            skip(machine,answer if crc_good else 0)
        elif pc==scope.prefix:
            dispatch_calls += 1
            if compact:
                assert machine.reg_read(UC_ARM_REG_R0)==scope.buffer
                assert machine.reg_read(UC_ARM_REG_R1)&0xFF==length
            else:
                count = machine.reg_read(UC_ARM_REG_R0)&0xFF
                pattern = machine.reg_read(UC_ARM_REG_R1)
                address = machine.reg_read(UC_ARM_REG_R2 if scope.native else UC_ARM_REG_R3)
                assert address==scope.buffer and count in (5,6,7), (pc,hex(address),count)
                compared.append(bytes(machine.mem_read(pattern,count)).decode('ascii'))
            prefix_return = machine.reg_read(UC_ARM_REG_LR)&~1

    def write(_machine,_operation,address,width,value,_user):
        if address in (scope.state,scope.length) or scope.buffer<=address<scope.buffer+256:
            writes.append((address,width,value))

    cpu.hook_add(UC_HOOK_CODE,advance)
    cpu.hook_add(UC_HOOK_MEM_WRITE,write)
    summaries = []
    for length,command,crc_good in cases:
        compared.clear()
        result.clear()
        writes.clear()
        seen_crc.clear()
        prefix_return = None
        instructions = dispatch_calls = 0
        cpu.reg_write(UC_ARM_REG_SP,0x2007FFF0)
        cpu.reg_write(UC_ARM_REG_XPSR,1 << 24)
        cpu.reg_write(UC_ARM_REG_LR,STOP | 1)
        cpu.reg_write(UC_ARM_REG_R0,13)
        cpu.mem_write(scope.state,bytes((length,)))
        cpu.mem_write(scope.length,b'\xa7')
        buffer = bytearray(b'!'*256)
        buffer[:len(command)] = command
        cpu.mem_write(scope.buffer,bytes(buffer))
        buffer[length] = 0
        expected, visits = model(length,buffer,crc_good)
        cpu.emu_start(scope.entry | 1,0,count=4500)
        assert result==[expected], (length,command,crc_good,result,expected)
        if compact:
            assert dispatch_calls==int(crc_good), (length,command,crc_good,dispatch_calls)
        else:
            assert compared==list(visits), (length,command,crc_good,compared,visits)
        assert writes==[(scope.buffer+length,1,0),(scope.state,1,(length+1)&255),
                        (scope.length,1,length),(scope.state,1,255)], (length,command,writes)
        assert cpu.mem_read(scope.buffer,256)==bytes(buffer)
        observation = {'length':length,'prefixHex':command.hex(),'crcGood':crc_good,
                       'dispatch':result[0],'testedPrefixes':compared.copy()}
        if measured:
            observation.update(executedInstructions=instructions,dispatchCalls=dispatch_calls)
        summaries.append(observation)
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifact',type=Path,default=COMPACT)
    args = parser.parse_args()
    before = verify_snapshot(PROJECT)
    assert sha(SOURCE)==SOURCE_SHA
    source = SOURCE.read_text(encoding='cp1251')
    checked = re.findall(r"\bTestFirstStr\((\d+),'([^']+)',arh\)",source,re.I)
    assert [(int(size),name.encode('ascii')) for size,name in checked]==[(len(cmd),cmd) for cmd in COMMANDS]
    arm_path = args.artifact/'GOZWindow.bin'
    assert sha(arm_path)==ARM_SHA
    binary = REFERENCE.read_bytes()
    cases = make_cases()
    mparm = run_cases(binary,native_scope(binary),cases)
    arm = run_cases(arm_path.read_bytes(),arm_scope(args.artifact),cases)
    assert mparm==arm
    result = {'nativeSha256':BIN_SHA256,'armSha256':ARM_SHA,'sourceSha256':SOURCE_SHA,
              'cases':arm,'outcomes':dict(collections.Counter(case['dispatch'] for case in arm))}
    assert before==verify_snapshot(PROJECT)
    WORK.mkdir(parents=True,exist_ok=True)
    (WORK/'oracle.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(len(arm),'byte-buffer dispatch cases matched,',len(result['outcomes']),'distinct outcomes')


if __name__=='__main__':
    main()
