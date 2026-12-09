"""Compare GOZ-G2T's four Byte comparisons at two thresholds with archived Thumb."""

import argparse
import hashlib
import itertools
import re
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP

import apc
from audit_aero15t_dtcm_startup import machine_bytes
from compat import goz_window_compile_with
from compat.corpus import verify_snapshot
from run_dma_config import write
from run_f767_goz_uart import EXIT, FLASH, SP, build_machine, load, read_symbols, store
from run_goz_g2t_irq_org import LISTING, LISTING_SHA
from test_f767_fixed_byte_predicate import OWNER, PERF, PROGRAM, TARGET, source
from test_goz_g2t_primitive_with import ROOT


WORK = apc.ROOT / 'build/goz-g2t-byte-predicate'
START, END = 0x0800D306, 0x0800D3B2
INPUTS, OUTPUT = 0x2000F09C, 0x2000F018
LITERALS = (0x0800D534,0x0800D538,0x0800D53C,0x0800D540,0x0800D544,0x0800D548)


def native_code():
    data = LISTING.read_bytes()
    assert hashlib.sha256(data).hexdigest() == LISTING_SHA
    text = data.decode('cp1251')
    rows = {int(address,16):(opcode,operand) for address,opcode,operand in
            re.findall(r'^0x([\dA-Fa-f]+)\s+0x([\dA-Fa-f]+)[ \t]+(\S[^\r\n]*)',text,re.M)}
    image = bytearray(LITERALS[-1]-FLASH+4)
    image[START-FLASH:END-FLASH] = machine_bytes(rows,START,END)
    for address,value in zip(LITERALS,(*range(INPUTS,INPUTS+4),OUTPUT,OUTPUT),strict=True):
        raw = machine_bytes(rows,address,address+4)
        assert struct.unpack('<I',raw)[0] == value
        image[address-FLASH:address-FLASH+4] = raw
    assert re.search(r'^0x2000F000\s+\[1208\]\s+_MainVar\s*$',text,re.M)
    return bytes(image)


def compile_probes():
    lines = (ROOT/'uMainCycle.mpas').read_bytes().decode('cp1251').splitlines()
    statements = '\n'.join(lines[139:150])
    assert statements.count('MainVar.uFront') == 8
    owner = write(WORK/'inputs/uMainVar.mpas',OWNER)
    perf = write(WORK/'inputs/uPerf.mpas',PERF)
    main = write(WORK/'inputs'/(PROGRAM+'.mpas'),source(statements))
    for profile in ('debug','release'):
        with patch.object(goz_window_compile_with,'verify_project',return_value={str(main):{}}):
            apc.build(main,[owner,perf],WORK/profile,profile,target=TARGET)


def observe(image,entry,stop,values,flags):
    cpu = build_machine(image)
    cpu.mem_write(INPUTS-1,b'\x19'+bytes(values)+b'\xC3')
    store(cpu,OUTPUT-4,0x12345678)
    store(cpu,OUTPUT,flags)
    store(cpu,OUTPUT+4,0x87654321)
    trace = []

    def memory(machine,access,address,width,value,_):
        if access == UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(address,width),'little')
        trace.append(('read' if access==UC_MEM_READ else 'write',address,width,value))

    for first,last in ((INPUTS-1,INPUTS+4),(OUTPUT-4,OUTPUT+7)):
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=first,end=last)
    cpu.emu_start(entry|1,stop,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop and cpu.reg_read(UC_ARM_REG_SP)==SP
    assert bytes(cpu.mem_read(INPUTS-1,6)) == b'\x19'+bytes(values)+b'\xC3'
    assert load(cpu,OUTPUT-4)==0x12345678 and load(cpu,OUTPUT+4)==0x87654321
    return trace,load(cpu,OUTPUT)


def expected(values,flags):
    trace = []
    for bit,threshold in ((26,200),(27,100)):
        trace.extend(('read',INPUTS+index,1,value) for index,value in enumerate(values))
        trace.append(('read',OUTPUT,4,flags))
        flags = (flags & ~(1<<bit)) | (int(any(value < threshold for value in values))<<bit)
        trace.append(('write',OUTPUT,4,flags))
    return trace,flags


def cases():
    yield from itertools.product((99,100,199,200,255),repeat=4)
    for chosen, value in itertools.product(range(4),range(256)):
        candidate = [255]*4
        candidate[chosen] = value
        yield tuple(candidate)


def verify(archive_only):
    native = native_code()
    for count, values in enumerate(cases(),1):
        flags = (0xFFFFFFFF,0xA15501A5,0x9800F00F,0)[count%4]
        actual = observe(native,START,END,values,flags)
        assert actual == expected(values,flags),(values,flags,actual)
    print('archive',count,'matching cases',flush=True)
    if archive_only:
        return
    for profile in ('debug','release'):
        folder = WORK/profile
        image = (folder/(PROGRAM+'.bin')).read_bytes()
        entry = read_symbols(folder/(PROGRAM+'.symbols.txt'))[f'P${PROGRAM.upper()}_$$_UPDATEFLAGS']
        for count, values in enumerate(cases(),1):
            flags = (0xFFFFFFFF,0xA15501A5,0x9800F00F,0)[count%4]
            actual = observe(image,entry,EXIT,values,flags)
            assert actual == expected(values,flags),(profile,values,flags,actual)
        print(profile,count,'matching full traces. SHA-256',hashlib.sha256(image).hexdigest(),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--compile',action='store_true')
    mode.add_argument('--compile-only',action='store_true')
    mode.add_argument('--archive-only',action='store_true')
    args = parser.parse_args()
    verify_snapshot(ROOT)
    if args.compile or args.compile_only:
        compile_probes()
    if not args.compile_only:
        verify(args.archive_only)
    verify_snapshot(ROOT)


if __name__ == '__main__':
    main()
