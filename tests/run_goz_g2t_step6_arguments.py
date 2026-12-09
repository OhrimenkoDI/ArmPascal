"""Compare the five archived Step6Hidro call sites to Debug and Release."""

import argparse
import hashlib
import itertools
import re
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_PC,UC_ARM_REG_R0,UC_ARM_REG_R1,
                               UC_ARM_REG_R2,UC_ARM_REG_R3,UC_ARM_REG_SP)

import apc
from audit_aero15t_dtcm_startup import machine_bytes
from compat import goz_window_compile_with
from run_dma_config import write
from run_f767_goz_uart import FLASH, build_machine, read_symbols, store
from run_goz_g2t_irq_org import LISTING, LISTING_SHA
from test_goz_g2t_step6_arguments import FILES, LIGHT, STATE, TARGET, make_source


WORK = apc.ROOT / 'build/goz-g2t-step6-arguments'
NAME = 'G2TStep6Probe'
CALLS = ((0x0800F996,0x0800F9DE,11,7500,'window'),
         (0x0800FA02,0x0800FA3A,11,5000,'true'),
         (0x0800FFFA,0x0801002E,131,7500,'bit'),
         (0x08010052,0x0801008A,131,5000,'true'),
         (0x0801060E,0x08010648,329,5000,'true'))
ARG_REGS = (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)


def archive():
    data = LISTING.read_bytes()
    assert hashlib.sha256(data).hexdigest()==LISTING_SHA
    rows = {int(address,16):(opcode,operand) for address,opcode,operand in re.findall(
        r'^0x([\dA-Fa-f]+)\s+0x([\dA-Fa-f]+)[ \t]+(\S[^\r\n]*)',data.decode('cp1251'),re.M)}
    image = bytearray(0x08010900-FLASH)
    layout = []
    for first,last,*_ in CALLS:
        image[first-FLASH:last-FLASH] = machine_bytes(rows,first,last)
        data_addresses = []
        for address,(_,operand) in rows.items():
            if not first<=address<last:
                continue
            literal = re.search(r'^LDR\s+R\d+,\s*\[PC, #(\d+)\]',operand)
            if literal:
                offset = ((address+4)&~3)+int(literal[1])
                raw = machine_bytes(rows,offset,offset+4)
                image[offset-FLASH:offset-FLASH+4] = raw
                data_addresses.append(struct.unpack('<I',raw)[0])
        state, flags, back = data_addresses[:3]
        assert back==flags
        window = data_addresses[3] if len(data_addresses)==5 else None
        if len(data_addresses)>=4:
            assert data_addresses[-1]==flags
        layout.append((state,flags,window))
    return bytes(image),layout


def compile_probes():
    program = write(WORK/'inputs'/(NAME+'.mpas'), f'''program {NAME};
uses uMainCycle;
begin MainCycle(); while true do; end.
''')
    units = [write(WORK/'inputs'/path,data) for path,data in zip(FILES,(make_source(),STATE,LIGHT),strict=True)]
    for profile in ('debug','release'):
        with patch.object(goz_window_compile_with,'verify_project',return_value={str(units[0]):{}}):
            apc.build(program,units,WORK/profile,profile,target=TARGET)


def execute(image,entry,stop,layout,state,flags,window_value,level,speed,case,*,symbols=None):
    state_address, flag_address, window_address = layout
    cpu = build_machine(image,symbols)
    store(cpu,state_address,state)
    store(cpu,flag_address,flags)
    if window_address is not None:
        cpu.mem_write(window_address,bytes((window_value,)))
    reads = [(state_address,'state'),(flag_address,'flags')]
    if window_address is not None:
        reads.append((window_address,'window'))
    if symbols is None:
        cpu.reg_write(UC_ARM_REG_R2,level|0x8ACE0000)
    else:
        cpu.mem_write(symbols['U_$UMAINCYCLE_$$_SELECTOR'],bytes((case,)))
        for name,value in (('VLEVEL',level),('VSPEED',speed)):
            addr = symbols['U_$UMAINCYCLE_$$_'+name]
            cpu.mem_write(addr,struct.pack('<H',value))
            reads.append((addr,name.casefold()))
    trace = []

    def memory(machine,access,address,width,value,name):
        trace.append((name,width,int.from_bytes(machine.mem_read(address,width),'little')))

    for address,name in reads:
        cpu.hook_add(UC_HOOK_MEM_READ,memory,name,begin=address,end=address)
    cpu.emu_start(entry|1,stop,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop
    regs = tuple(cpu.reg_read(register) for register in ARG_REGS)
    stack = struct.unpack('<II',cpu.mem_read(cpu.reg_read(UC_ARM_REG_SP),8))
    return regs+stack,trace


def verify(archive_only):
    old_image, locations = archive()
    variants = []
    if not archive_only:
        for profile in ('debug','release'):
            folder = WORK/profile
            symbols = read_symbols(folder/(NAME+'.symbols.txt'))
            entry = symbols['UMAINCYCLE_$$_MAINCYCLE']
            callee, = [value for symbol,value in symbols.items() if '$$_STEP6HIDRO$' in symbol]
            layout = (0x2000F000,symbols['U_$UMAINCYCLE_$$_ALLFLAGS'],symbols['U_$ULIGHTHOUSE_$$_FIELDWINDOW'])
            variants.append((profile,(folder/(NAME+'.bin')).read_bytes(),symbols,entry,callee,layout))
    runs = 0
    for case,(first,last,offset,speed,dub) in enumerate(CALLS):
        for mask,window,state,level in itertools.product(range(8),(0,9,255),(0,0x80000000,0xFFFFFFFF),(0,32768,65535)):
            level = 860 if case==4 else level
            flags = (0xA55A01E3&~0x1C) | (mask<<2)
            args = ((state-offset)&0xFFFFFFFF,level,speed,mask&1,(mask>>1)&1,
                    0xFFFFFFFF if dub=='true' or (dub=='window' and window==9) else (mask>>2)&1)
            trace = [('state',4,state),('flags',4,flags),('flags',4,flags)]
            if dub=='window':
                trace.append(('window',1,window))
            if dub in ('window','bit'):
                trace.append(('flags',4,flags))
            evidence = execute(old_image,first,last,locations[case],state,flags,window,level,speed,case)
            assert evidence==(args,trace), (case,evidence,args,trace)
            new_trace = [trace[0],('vlevel',2,level),('vspeed',2,speed),*trace[1:]]
            for profile,image,symbols,entry,stop,layout in variants:
                evidence = execute(image,entry,stop,layout,state,flags,window,level,speed,case,symbols=symbols)
                assert evidence==(args,new_trace), (profile,case,evidence,args,new_trace)
            runs += 1
    print('archive' + (' / Debug / Release' if variants else ''),runs,'call-site ABI and RAM access traces per image')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only',action='store_true')
    parser.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    if not args.archive_only and not args.reuse:
        compile_probes()
    verify(args.archive_only)


if __name__=='__main__':
    main()
