"""Compare all four array Word operands in GOZ-G2T's online status update."""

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
from compat.frontend import tokenize
from run_dma_config import write
from run_f767_goz_uart import EXIT, FLASH, SP, build_machine, load, read_symbols, store
from run_goz_g2t_indexed_word_bit import ARRAY_BYTES, LISTING, LISTING_SHA, RECORD_BYTES, SNAPSHOT, TARGET


WORK = apc.ROOT / 'build/goz-g2t-online-word'
NAME = 'G2TOnlineWordProbe'
START, END = 0x0800DCBE, 0x0800DD2C
NATIVE_ARRAY, STATUS, FIELD = 0x2000A338, 0x2000F000, 10
BITS = (10,11,12,13)
LITERALS = range(0x0800DE84,0x0800DEA1,4)


def native_code():
    data = LISTING.read_bytes()
    assert hashlib.sha256(data).hexdigest()==LISTING_SHA
    text = data.decode('cp1251')
    rows = {int(address,16):(opcode,operand) for address,opcode,operand in
            re.findall(r'^0x([\dA-Fa-f]+)\s+0x([\dA-Fa-f]+)[ \t]+(\S[^\r\n]*)',text,re.M)}
    image = bytearray(LITERALS[-1]-FLASH+4)
    image[START-FLASH:END-FLASH] = machine_bytes(rows,START,END)
    values = itertools.chain.from_iterable((NATIVE_ARRAY+FIELD+i*RECORD_BYTES,STATUS) for i in range(4))
    for address,value in zip(LITERALS,values,strict=True):
        raw = machine_bytes(rows,address,address+4)
        assert struct.unpack('<I',raw)[0]==value
        image[address-FLASH:address-FLASH+4] = raw
    return bytes(image)


def compile_probes():
    original = (SNAPSHOT/'Navi/uCANDrive.mpas').read_bytes().decode('cp1251')
    definition = re.search(r'\btAllWord\s*=\s*record\b.*?\bend;',original,re.I|re.S)[0]
    declaration = re.search(r'\barUZparam\s*:\s*array\[1\.\.4\]\s+of\s+tAllWord;',original,re.I)[0]
    layout = ' '.join(token.text for token in tokenize(definition) if token.kind not in ('space','comment'))
    drive = write(WORK/'inputs/uCANDrive.mpas',f'unit uCANDrive; type {layout} var {declaration} implementation end.')
    old_perf = (SNAPSHOT/'uPerf.mpas').read_bytes().decode('cp1251')
    declarations = [re.search(rf'\bOnlineUZ{i}\s*:\s*sbit at MainStatus\.\d+;',old_perf)[0] for i in range(1,5)]
    perf = write(WORK/'inputs/uPerf.mpas',f'''unit uPerf;
var MainStatus:DWord; absolute ${STATUS:X};
{' '.join(declarations)}
implementation end.
''')
    lines = (SNAPSHOT/'uMainCycle.mpas').read_bytes().decode('cp1251').splitlines()
    body = '\n'.join(lines[325:329])
    assert body.count('TimerOnlineUZ = 0')==4
    main = write(WORK/'inputs'/(NAME+'.mpas'),f'''program {NAME};
uses uCANDrive,uPerf;
procedure UpdateOnline; begin {body} end;
begin UpdateOnline(); while true do; end.
''')
    for profile in ('debug','release'):
        with patch.object(goz_window_compile_with,'verify_project',return_value={str(main):{}}):
            apc.build(main,[drive,perf],WORK/profile,profile,target=TARGET)


def observe(image,entry,stop,array,values,flags):
    cpu = build_machine(image)
    sentinel = bytearray((i*97+11)&255 for i in range(ARRAY_BYTES))
    for index,value in enumerate(values):
        struct.pack_into('<H',sentinel,index*RECORD_BYTES+FIELD,value)
    cpu.mem_write(array,bytes(sentinel))
    store(cpu,STATUS,flags)
    trace = []

    def memory(machine,access,address,width,value,_):
        if access==UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(address,width),'little')
        normalized = 'status' if STATUS<=address<STATUS+4 else address-array
        trace.append(('read' if access==UC_MEM_READ else 'write',normalized,width,value))

    for first,size in ((array,ARRAY_BYTES),(STATUS,4)):
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=first,end=first+size-1)
    cpu.emu_start(entry|1,stop,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop and cpu.reg_read(UC_ARM_REG_SP)==SP
    assert bytes(cpu.mem_read(array,ARRAY_BYTES))==sentinel
    return trace,load(cpu,STATUS)


def expected(values,flags):
    trace = []
    for index,(bit,value) in enumerate(zip(BITS,values,strict=True)):
        trace.extend([('read',index*RECORD_BYTES+FIELD,2,value),('read','status',4,flags)])
        flags = (flags&~(1<<bit)) | (int(value==0)<<bit)
        trace.append(('write','status',4,flags))
    return trace,flags


def verify(archive_only):
    image = native_code()
    cases = list(itertools.product((0,1,0x8000,0xFFFF),repeat=4))
    seeds = (0,0xFFFFFFFF,0xA55A00FF,0x6CB70301)
    for index,values in enumerate(cases):
        flags = seeds[index%len(seeds)]
        assert observe(image,START,END,NATIVE_ARRAY,values,flags)==expected(values,flags), values
    print('archive',len(cases),'matching online status traces',flush=True)
    if archive_only:
        return
    for profile in ('debug','release'):
        folder = WORK/profile
        image = (folder/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(folder/(NAME+'.symbols.txt'))
        array,entry = (symbols[name] for name in ('U_$UCANDRIVE_$$_ARUZPARAM',f'P${NAME.upper()}_$$_UPDATEONLINE'))
        for index,values in enumerate(cases):
            flags = seeds[index%len(seeds)]
            actual = observe(image,entry,EXIT,array,values,flags)
            assert actual==expected(values,flags),(profile,values,actual)
        print(profile,len(cases),'matching full traces. SHA-256',hashlib.sha256(image).hexdigest(),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--compile',action='store_true')
    options.add_argument('--compile-only',action='store_true')
    options.add_argument('--archive-only',action='store_true')
    args = parser.parse_args()
    verify_snapshot(SNAPSHOT)
    if args.compile or args.compile_only:
        compile_probes()
    if not args.compile_only:
        verify(args.archive_only)
    verify_snapshot(SNAPSHOT)


if __name__ == '__main__':
    main()
