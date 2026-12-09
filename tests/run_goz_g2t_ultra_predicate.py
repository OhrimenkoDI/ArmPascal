"""Compare GOZ-G2T's signed TimerUltraSlow branches and repeated reads with mPARM."""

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
from run_f767_goz_uart import EXIT, FLASH, SP, build_machine, read_symbols, store
from run_goz_g2t_irq_org import LISTING, LISTING_SHA
from test_f767_signed_bound_predicate import CONSTANTS, PERF, PROGRAM, STATE, TARGET, source
from test_goz_g2t_primitive_with import ROOT


WORK = apc.ROOT / 'build/goz-g2t-ultra-predicate'
START, END = 0x0800D47A, 0x0800D57A
NATIVE_FLAGS, NATIVE_TIMER = 0x200007D0, 0x2000D38A
LITERALS = {0x0800D54C:NATIVE_FLAGS,0x0800D550:NATIVE_FLAGS,
            0x0800D554:NATIVE_TIMER,0x0800D800:NATIVE_TIMER}
BITS = (15,13,15,13)
TIMERS = (-32768,-32767,-2,-1,0,1,2,3,32766,32767)


def native_code():
    data = LISTING.read_bytes()
    assert hashlib.sha256(data).hexdigest()==LISTING_SHA
    text = data.decode('cp1251')
    assert re.search(r'^0x200007D0\s+\[4\]\s+_AllBits\s*$',text,re.M)
    assert re.search(r'^0x2000D38A\s+\[2\]\s+_TimerUltraSlow\s*$',text,re.M)
    rows = {int(address,16):(opcode,operand) for address,opcode,operand in
            re.findall(r'^0x([\dA-Fa-f]+)\s+0x([\dA-Fa-f]+)[ \t]+(\S[^\r\n]*)',text,re.M)}
    image = bytearray(max(LITERALS)-FLASH+4)
    for first,last in ((START,0x0800D504),(0x0800D558,END)):
        image[first-FLASH:last-FLASH] = machine_bytes(rows,first,last)
    for address,value in LITERALS.items():
        data = machine_bytes(rows,address,address+4)
        assert struct.unpack('<I',data)[0]==value
        image[address-FLASH:address-FLASH+4] = data
    return bytes(image)


def compile_probes():
    lines = (ROOT/'uMainCycle.mpas').read_bytes().decode('cp1251').splitlines()
    statements = '\n'.join(lines[166:168])
    assert 'TimerUltraSlow>0' in statements and 'TimerUltraSlow<cUltraSon' in statements
    state = write(WORK/'inputs/uMainVar.mpas',STATE)
    perf = write(WORK/'inputs/uPerf.mpas',PERF)
    constants = write(WORK/'inputs/uMainConst.mpas',CONSTANTS)
    main = write(WORK/'inputs'/(PROGRAM+'.mpas'),source(statements))
    for profile in ('debug','release'):
        with patch.object(goz_window_compile_with,'verify_project',return_value={str(main):{}}):
            apc.build(main,[state,perf,constants],WORK/profile,profile,target=TARGET)


def observe(image,entry,stop,flags_address,timer_address,words,counter):
    cpu = build_machine(image)
    cpu.mem_write(timer_address-2,b'\x11\x77'+struct.pack('<h',counter)+b'\x5A\xCD')
    store(cpu,flags_address,words[0])
    trace = []
    flag_reads = iter(words)

    def memory(machine,access,address,width,value,_):
        if access==UC_MEM_READ:
            if address==flags_address:
                store(machine,flags_address,next(flag_reads))
            value = int.from_bytes(machine.mem_read(address,width),'little')
        name = {flags_address:'flags',timer_address:'timer'}.get(address,address)
        trace.append(('read' if access==UC_MEM_READ else 'write',name,width,value))

    for low,high in ((flags_address,flags_address+3),(timer_address-2,timer_address+3)):
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=low,end=high)
    cpu.emu_start(entry|1,stop,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop and cpu.reg_read(UC_ARM_REG_SP)==SP
    assert next(flag_reads,None) is None
    assert bytes(cpu.mem_read(timer_address-2,2))==b'\x11\x77'
    assert bytes(cpu.mem_read(timer_address+2,2))==b'\x5A\xCD'
    return trace,struct.unpack('<h',cpu.mem_read(timer_address,2))[0]


def cases():
    for timer,choices in itertools.product(TIMERS,itertools.product((0,1),repeat=4)):
        words = tuple(0xA7520001 | value<<bit for value,bit in zip(choices,BITS,strict=True))
        yield timer,choices,words


def expected(timer,flags,words):
    trace = []
    for i, change in ((0,-1),(2,1)):
        trace.extend(('read','flags',4,word) for word in words[i:i+2])
        trace.append(('read','timer',2,timer&0xFFFF))
        required_flags = (0,0) if change<0 else (1,1)
        within_bound = timer>0 if change<0 else timer<2
        if flags[i:i+2]==required_flags and within_bound:
            trace.append(('read','timer',2,timer&0xFFFF))
            timer += change
            trace.append(('write','timer',2,timer&0xFFFF))
    return trace,timer


def verify(archive_only):
    native = native_code()
    for count,(timer,flags,words) in enumerate(cases(),1):
        history = observe(native,START,END,NATIVE_FLAGS,NATIVE_TIMER,words,timer)
        assert history==expected(timer,flags,words),(timer,flags,history)
    print('archive',count,'matching signed traces',flush=True)
    if archive_only:
        return
    for profile in ('debug','release'):
        output = WORK/profile
        image = (output/(PROGRAM+'.bin')).read_bytes()
        symbols = read_symbols(output/(PROGRAM+'.symbols.txt'))
        entry = symbols[f'P${PROGRAM.upper()}_$$_UPDATECOUNTER']
        flags_storage,timer_storage = (symbols[name] for name in ('U_$UPERF_$$_ALLBITS','U_$UMAINVAR_$$_TIMERULTRASLOW'))
        for count,(timer,flags,words) in enumerate(cases(),1):
            actual = observe(image,entry,EXIT,flags_storage,timer_storage,words,timer)
            assert actual==expected(timer,flags,words),(profile,timer,flags,actual)
        print(profile,count,'matching signed traces. SHA-256',hashlib.sha256(image).hexdigest(),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--compile',action='store_true')
    options.add_argument('--compile-only',action='store_true')
    options.add_argument('--archive-only',action='store_true')
    args = parser.parse_args()
    verify_snapshot(ROOT)
    if args.compile or args.compile_only:
        compile_probes()
    if not args.compile_only:
        verify(args.archive_only)
    verify_snapshot(ROOT)


if __name__ == '__main__':
    main()
