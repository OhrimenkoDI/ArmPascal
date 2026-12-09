"""Compare bounded GOZ-G2T decimal field conversion with the archived firmware."""

import argparse
import hashlib
import itertools
from pathlib import Path
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2,UC_ARM_REG_FPEXC,UC_ARM_REG_FPSCR,
                               UC_ARM_REG_PC,UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,
                               UC_ARM_REG_S0,UC_ARM_REG_SP)

import apc
from audit_goz_g2t_reset import read_archive
from compat import goz_window_strtofloat as decimal_scope
from run_dma_config import write
from run_f767_goz_uart import EXIT, SP, build_machine, read_symbols
from run_goz_g2t_compile_with import extract_routine


WORK = apc.ROOT / 'build/goz-g2t-strtofloat'
SNAPSHOT = apc.ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-G2T/Libs/uLibProc.mpas'
REFERENCE = Path(r'C:\Users\OkhrimenkoDI\YandexDisk\2021-ODI\2021-STM\03-GOZ\GOZ-G2T')
NAME = 'G2TNumStrFProbe'
INPUT, SEED_CODE = 0x20042000,0x0801FE00
NATIVE_ENTRY, NATIVE_BUFFER = 0x0800C354,0x2000BD6C
ROUNDINGS = (0,0x00C00000)
FIELDS = (b'0',b'1',b'-1',b'701',b'999999999',b'0.1',b'12.34',b'-12.34',b'  15  ',
          b'123456789.123456789',b'0.001234567',b'-0.0',b'10.')


def compile_probes():
    legacy = chr(10).join(SNAPSHOT.read_bytes().decode('cp1251').splitlines())
    extractor = extract_routine(legacy,'procedure','NumStrS')
    parser = extract_routine(legacy,'function','NumStrF')
    unit = write(WORK/'inputs/uLibProc.mpas',f'''unit uLibProc;
{parser.splitlines()[0]}
implementation
var str50:string[500];
{extractor}
{parser}
end.
''')
    program = write(WORK/'inputs'/(NAME+'.mpas'),f'''program {NAME};
uses uLibProc;
var MessageText:string[6001]; Number:Real;
begin
  Number := NumStrF(MessageText,0);
  while true do;
end.
''')
    pins = {decimal_scope.G2T_FIX:hashlib.sha256(unit.read_bytes()).hexdigest()}
    for profile in ('debug','release'):
        with patch.dict(decimal_scope.PROFILES,pins):
            apc.build(program,[unit],WORK/profile,profile,target=decimal_scope.TARGET,
                      fixes=(decimal_scope.G2T_FIX,))


def observe(image,entry,buffer,message,index,rounding,*,symbols=None):
    cpu = build_machine(image,symbols)
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    cpu.mem_write(SEED_CODE,bytes.fromhex('e1 ee 10 0a'))  # vmsr fpscr, r0
    cpu.reg_write(UC_ARM_REG_R0,rounding)
    cpu.emu_start(SEED_CODE|1,SEED_CODE+4,count=1)
    cpu.mem_write(INPUT,message+b'\x00')
    cpu.mem_write(buffer-1,b'\xA5'*503)
    cpu.reg_write(UC_ARM_REG_R0,INPUT)
    cpu.reg_write(UC_ARM_REG_R1,index if symbols is None else len(message))
    cpu.reg_write(UC_ARM_REG_R2,index)
    trace = []

    def store(_cpu,_access,at,size,value,_):
        assert buffer<=at and at+size<=buffer+501,(hex(at),size)
        trace.append((at-buffer,size,value))

    cpu.hook_add(UC_HOOK_MEM_WRITE,store,begin=buffer-1,end=buffer+501)
    cpu.emu_start(entry|1,EXIT,count=350000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT and cpu.reg_read(UC_ARM_REG_SP)==SP
    assert cpu.mem_read(buffer-1,1)==cpu.mem_read(buffer+501,1)==b'\xA5'
    raw = bytes(cpu.mem_read(buffer,501))
    assert 0 in raw
    result = cpu.reg_read(UC_ARM_REG_S0 if symbols is None else UC_ARM_REG_R0)
    return result,cpu.reg_read(UC_ARM_REG_FPSCR),raw.split(b'\x00',1)[0],trace


def archive_cases():
    for field,index,rounding in itertools.product(FIELDS,(0,1,2),ROUNDINGS):
        message = b'key='+b';'.join([b'6']*index+[field,b'99'])+b'*'
        yield message,index,rounding


def verify(reference, archive_only):
    old_image,_,_ = read_archive(reference)
    archived = {}
    for message,index,rounding in archive_cases():
        archived[message,index,rounding] = observe(old_image,NATIVE_ENTRY,NATIVE_BUFFER,message,index,rounding)
    print(len(archived),'safe archived conversion cases',flush=True)
    if archive_only:
        for field in FIELDS:
            row=archived[b'key='+field+b';99*',0,0]
            print(repr(field),hex(row[0]),hex(row[1]),repr(row[2]))
        return
    for profile in ('debug','release'):
        out = WORK/profile
        image = (out/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(out/(NAME+'.symbols.txt'))
        entry, = (value for label,value in symbols.items() if label.startswith('ULIBPROC_$$_NUMSTRF$'))
        buffer = symbols['U_$ULIBPROC_$$_STR50']
        for (message,index,rounding),old in archived.items():
            current = observe(image,entry,buffer,message,index,rounding,symbols=symbols)
            assert current[:3]==old[:3],(profile,message,index,rounding,current[:3],old[:3])
        for length in (498,499,500,501,5996):
            message = b'key='+b'7'*length+b'*'
            result,flags,value,trace = observe(image,entry,buffer,message,0,0,symbols=symbols)
            expected = (b'7'*498+b'.0' if length==498 else b'7'*length if length<=500 else b'.0')
            assert result==flags==0 and value==expected,(profile,length,result,flags,len(value))
        for message,index in ((b'key=1;2*ignored',7),(b'key=',0),(b'empty',0),(b'key=;99*',0)):
            result,flags,value,_ = observe(image,entry,buffer,message,index,0,symbols=symbols)
            assert result==flags==0 and value==b'.0',(profile,message,index,result,flags,value)
        print(profile,len(archived),'archived values, flags and strings match; 9 bounded output cases',flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive',type=Path,default=REFERENCE)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--archive-only',action='store_true')
    modes.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    if not (args.archive_only or args.reuse):
        compile_probes()
    verify(args.archive,args.archive_only)


if __name__=='__main__':
    main()
