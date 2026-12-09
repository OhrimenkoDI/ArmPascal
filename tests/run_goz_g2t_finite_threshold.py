"""Exercise GOZ-G2T's ordered direction thresholds against the archived code."""

import argparse
import hashlib
import itertools
import math
import re
import struct
from unittest.mock import patch

from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_R9, UC_ARM_REG_SP)

import apc
from audit_aero15t_dtcm_startup import machine_bytes
from compat import goz_window_compile_with
from compat.corpus import verify_snapshot
from run_dma_config import write
from run_f767_goz_uart import EXIT, FLASH, SP, build_machine, load, read_symbols, store
from run_goz_g2t_irq_org import LISTING, LISTING_SHA
from run_goz_g2t_primitive_with import LIBRARY
from test_goz_g2t_finite_threshold import DRIVE, FORM, MATH, MODULE, PERF, STATE, TARGET
from test_goz_g2t_primitive_with import ROOT


WORK = apc.ROOT / 'build/goz-g2t-finite-threshold'
NAME = 'G2TDirectionProbe'
START, END = 0x08006844,0x080068C0
VALUE, OUTPUT = 0x2000D434,0x2000F018
SPEED_START, SPEED_END, SPEED = 0x080067E4,0x0800683E,0x2000A340
VMSR, VMSR_STOP = 0x0801FFE0,0x0801FFE4
SAMPLES = (0xC1200001,0xC1200000,0xC11FFFFF,0x41200000,0x41200001,0x411FFFFF,
           0,0x80000000,0x7F800000,0xFF800000,0x7FC00001,0x7F800001,0xFFC00001)
MASK = 0xF00
SEEDS = (0,0xFFFFFFFE,0xA55A0140,0x51AA8A31)


def archive_code():
    data = LISTING.read_bytes()
    assert hashlib.sha256(data).hexdigest()==LISTING_SHA
    rows = {int(address,16):(opcode,operand) for address,opcode,operand in
            re.findall(r'^0x([\dA-Fa-f]+)\s+0x([\dA-Fa-f]+)[ \t]+(\S[^\r\n]*)',data.decode('cp1251'),re.M)}
    image = bytearray(0x0800A6A8-FLASH)
    for first,last in ((SPEED_START,END),(0x08000C74,0x08000C96),*LIBRARY):
        image[first-FLASH:last-FLASH] = machine_bytes(rows,first,last)
    for address,value in ((0x08006980,VALUE),(0x0800693C,SPEED),(0x08006984,0x43960000),
                          (0x08006988,0x3DCCCCCD),(0x0800698C,0x3F666666),*((address,OUTPUT) for address in range(0x08006990,0x080069A0,4))):
        raw = machine_bytes(rows,address,address+4)
        assert struct.unpack('<I',raw)[0]==value
        image[address-FLASH:address-FLASH+4] = raw
    return bytes(image)


def compile_probes():
    # The canonical helper is separate from the proven finite controller path.
    # It supplies injected nonfinite input to the same typed comparisons.
    controller = MODULE.replace('implementation\n', '''procedure CompareInjected(value:Real);
implementation
procedure CompareInjected(value:Real);
var up,down:Boolean;
begin
  up:=value>10.0;
  down:=value<-10.0;
  if up then ox1FrontUp:=1 else ox1FrontUp:=0;
  if down then ox1FrontDn:=1 else ox1FrontDn:=0;
  ox2BackUp:=ox1FrontUp;
  ox2BackDn:=ox1FrontDn;
end;
''').format(body=' '.join(FORM))
    units = [write(WORK/'inputs'/(name+'.mpas'),source) for name,source in (
        ('uMainCycle',controller),('uMainVar',STATE),('uPerf',PERF),('uCANDrive',DRIVE),('uLibProc',MATH))]
    main = write(WORK/'inputs'/(NAME+'.mpas'),f'''program {NAME};
uses uMainCycle;
begin Step6Hidro(3,0,1,false,false,false); CompareInjected(0.0); while true do; end.
''')
    for profile in ('debug','release'):
        with patch.object(goz_window_compile_with,'verify_project',return_value={str(units[0]):{}}):
            apc.build(main,units,WORK/profile,profile,target=TARGET)


def machine(image,flags,symbols=None,*,fpscr=0x00C00000):
    cpu = build_machine(image,symbols)
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    cpu.mem_write(VMSR,bytes.fromhex('e1 ee 10 0a'))
    cpu.reg_write(UC_ARM_REG_R0,fpscr)
    cpu.emu_start(VMSR|1,VMSR_STOP,count=1)
    store(cpu,OUTPUT,flags)
    store(cpu,OUTPUT-4,0x11223344)
    store(cpu,OUTPUT+4,0x55667788)
    return cpu


def run(cpu,entry,stop):
    cpu.emu_start(entry|1,stop,count=3000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop and cpu.reg_read(UC_ARM_REG_SP)==SP
    assert load(cpu,OUTPUT-4)==0x11223344 and load(cpu,OUTPUT+4)==0x55667788
    return load(cpu,OUTPUT)


def expected(value,flags,archived=False):
    up = value>10.0
    down = value<-10.0 or (archived and math.isnan(value))
    return (flags&~MASK) | int(up)*0x500 | int(down)*0xA00


def speed_inputs():
    return itertools.product(range(-599,600,7), (0,1,13,256,5000,7500,32767,32768,65535))


def native_speed(image, half_steps, speed):
    cpu=machine(image,0)
    store(cpu,VALUE,struct.unpack('<I',struct.pack('<f',half_steps/2))[0])
    cpu.reg_write(UC_ARM_REG_R3,speed)
    cpu.emu_start(SPEED_START|1,SPEED_END,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC)==SPEED_END and cpu.reg_read(UC_ARM_REG_SP)==SP
    return struct.unpack('<H',cpu.mem_read(SPEED,2))[0]


def arm_speed(image,symbols,step,array,half_steps,speed,*,fpscr):
    cpu=machine(image,0,symbols,fpscr=fpscr)
    cpu.mem_write(0x2000F0D4,struct.pack('<hh',1000,1000-half_steps))
    for register,value in zip((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3),
                              (3,1000,speed,0),strict=True):
        cpu.reg_write(register,value)
    cpu.mem_write(SP,bytes(8))
    run(cpu,step,EXIT)
    return struct.unpack('<H',cpu.mem_read(array,2))[0]


def verify(archive_only):
    archive = archive_code()
    for value,flags in itertools.product(SAMPLES,SEEDS):
        raw = struct.pack('<I',value)
        cpu = machine(archive,flags)
        cpu.mem_write(VALUE,raw)
        result = run(cpu,START,END)
        assert result==expected(struct.unpack('<f',raw)[0],flags,archived=True),(value,flags,result)
    print('archive',len(SAMPLES)*len(SEEDS),'threshold cases; unordered input sets downward bits',flush=True)
    reference = {case:native_speed(archive,*case) for case in speed_inputs()}
    print('archive',len(reference),'finite speed conversions',flush=True)
    if archive_only:
        return
    for profile in ('debug','release'):
        folder = WORK/profile
        image = (folder/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(folder/(NAME+'.symbols.txt'))
        probe = symbols['UMAINCYCLE_$$_COMPAREINJECTED$SINGLE']
        step = next(addr for name,addr in symbols.items() if name.startswith('UMAINCYCLE_$$_STEP6HIDRO$'))
        for value,flags in itertools.product(SAMPLES,SEEDS):
            cpu = machine(image,flags,symbols)
            cpu.reg_write(UC_ARM_REG_R0,value)
            assert run(cpu,probe,EXIT)==expected(struct.unpack('<f',struct.pack('<I',value))[0],flags)
        levels = (985,989,990,991,999,1000,1009,1010,1011,1015)
        for left,right,flags in itertools.product(levels,levels,SEEDS):
            cpu = machine(image,flags,symbols)
            cpu.mem_write(0x2000F0D4,struct.pack('<hh',left,right))
            registers = (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)
            for register,value in zip(registers,(3,1000,1,0),strict=True):
                cpu.reg_write(register,value)
            cpu.mem_write(SP,bytes(8))
            result = run(cpu,step,EXIT)
            assert result==expected((2000-left-right)/2,flags),(profile,left,right,flags,result)
        array = symbols['U_$UCANDRIVE_$$_ARUZPARAM']
        cold_changes = []
        for (half_steps,speed),value in reference.items():
            args = (image,symbols,step,array,half_steps,speed)
            actual = arm_speed(*args,fpscr=0x00C00000)
            assert actual==value,(profile,half_steps,speed,value,actual)
            cold = arm_speed(*args,fpscr=0)
            if cold!=value:
                cold_changes.append((half_steps,speed,value,cold))
        print(profile,len(reference),'exact speed conversions; cold FPSCR differences',len(cold_changes),
              cold_changes[:12],flush=True)
        print(profile,len(SAMPLES)*len(SEEDS),'injected threshold cases and',len(levels)**2*len(SEEDS),
              'finite input cases; SHA-256',hashlib.sha256(image).hexdigest(),flush=True)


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
