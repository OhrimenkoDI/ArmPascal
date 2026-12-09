"""Compare bounded decimal field conversion with the GOZ-G2T or Aero15t archive."""

import argparse
import hashlib
import itertools
import json
from pathlib import Path
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2,UC_ARM_REG_FPEXC,UC_ARM_REG_FPSCR,
                               UC_ARM_REG_PC,UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,
                               UC_ARM_REG_S0,UC_ARM_REG_SP)

import apc
from audit_goz_g2t_reset import intel_hex, read_archive
from compat import goz_window_strtofloat as decimal_scope
from run_dma_config import write
from run_f767_goz_uart import EXIT, FLASH, SP, build_machine, read_symbols
from run_goz_g2t_compile_with import extract_routine


WORK = apc.ROOT / 'build/goz-g2t-strtofloat'
SNAPSHOT = apc.ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-G2T/Libs/uLibProc.mpas'
REFERENCE = Path(r'C:\Users\OkhrimenkoDI\YandexDisk\2021-ODI\2021-STM\03-GOZ\GOZ-G2T')
NAME = 'G2TNumStrFProbe'
AERO_REFERENCE = Path('C:/Project/2026-STM/Aero15t')
AERO_SNAPSHOT = SNAPSHOT.parents[2] / 'Aero15t/Libs/uLibProc.mpas'
AERO_BIN_SHA = '38ba4e167adfbf38e5f40147b5274826b9835055838b2947da623f6ce076bef3'
AERO_HEX_SHA = 'e099cfa6796e8e1e7e34078bd32dddf39cb383b88284093c3f6043e27352a618'
AERO_ENTRY, AERO_BUFFER = 0x08001B7C, 0x200082B4
INPUT, SEED_CODE = 0x20042000,0x0801FE00
NATIVE_ENTRY, NATIVE_BUFFER = 0x0800C354,0x2000BD6C
ROUNDINGS = (0,0x00C00000)
FIELDS = (b'0',b'1',b'-1',b'701',b'999999999',b'0.1',b'12.34',b'-12.34',b'  15  ',
          b'123456789.123456789',b'0.001234567',b'-0.0',b'10.')


def compile_probes(work, snapshot, name, fix):
    legacy = chr(10).join(snapshot.read_bytes().decode('cp1251').splitlines())
    extractor = extract_routine(legacy,'procedure','NumStrS')
    parser = extract_routine(legacy,'function','NumStrF')
    unit = write(work/'inputs/uLibProc.mpas',f'''unit uLibProc;
{parser.splitlines()[0]}
implementation
var str50:string[500];
{extractor}
{parser}
end.
''')
    program = write(work/'inputs'/(name+'.mpas'),f'''program {name};
uses uLibProc;
var MessageText:string[6001]; Number:Real;
begin
  Number := NumStrF(MessageText,0);
  while true do;
end.
''')
    pins = {fix:hashlib.sha256(unit.read_bytes()).hexdigest()}
    for profile in ('debug','release'):
        with patch.dict(decimal_scope.PROFILES,pins):
            apc.build(program,[unit],work/profile,profile,target=decimal_scope.TARGET,fixes=(fix,))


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


def read_aero_archive(directory):
    image = (directory/'Aero15t.bin').read_bytes()
    encoded = (directory/'Aero15t.hex').read_bytes()
    assert hashlib.sha256(image).hexdigest()==AERO_BIN_SHA
    assert hashlib.sha256(encoded).hexdigest()==AERO_HEX_SHA
    assert all(FLASH<=address<FLASH+len(image) and image[address-FLASH]==value
               for address,value in intel_hex(encoded.decode('ascii')).items())
    assert image[AERO_ENTRY-FLASH:AERO_ENTRY-FLASH+6]==bytes.fromhex('82b0cdf800e0')
    return image


def verify(reference, archive_only, work, name, *, aero=False):
    if aero:
        old_image, entry, buffer = read_aero_archive(reference), AERO_ENTRY, AERO_BUFFER
    else:
        old_image,_,_ = read_archive(reference)
        entry, buffer = NATIVE_ENTRY, NATIVE_BUFFER
    archived = {}
    for message,index,rounding in archive_cases():
        archived[message,index,rounding] = observe(old_image,entry,buffer,message,index,rounding)
    print(len(archived),'safe archived conversion cases',flush=True)
    if archive_only:
        for field in FIELDS:
            row=archived[b'key='+field+b';99*',0,0]
            print(repr(field),hex(row[0]),hex(row[1]),repr(row[2]))
        return
    report = {'archiveSha256':hashlib.sha256(old_image).hexdigest(),
              'archivedCases':len(archived), 'hardwareTested':False, 'profiles':{}}
    for profile in ('debug','release'):
        out = work/profile
        image = (out/(name+'.bin')).read_bytes()
        symbols = read_symbols(out/(name+'.symbols.txt'))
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
        report['profiles'][profile] = {'sha256':hashlib.sha256(image).hexdigest(),
                                       'archiveMatches':len(archived), 'boundsCases':9}
        print(profile,len(archived),'archived values, flags and strings match; 9 bounded output cases',flush=True)
    (work/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive',type=Path)
    parser.add_argument('--aero',action='store_true')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--archive-only',action='store_true')
    modes.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    if args.aero:
        work = WORK.with_name('aero15t-strtofloat')
        name = 'AeroNumStrFProbe'
        snapshot, fix, default = AERO_SNAPSHOT, decimal_scope.AERO_FIX, AERO_REFERENCE
    else:
        work, name, snapshot, fix, default = WORK, NAME, SNAPSHOT, decimal_scope.G2T_FIX, REFERENCE
    if not (args.archive_only or args.reuse):
        compile_probes(work,snapshot,name,fix)
    verify(args.archive or default,args.archive_only,work,name,aero=args.aero)


if __name__=='__main__':
    main()
