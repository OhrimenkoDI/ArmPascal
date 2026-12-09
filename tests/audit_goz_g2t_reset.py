"""Check the saved GOZ-G2T reset vector, RAM clear and FPU startup bytes."""

import argparse
import hashlib
import json
import re
from pathlib import Path
import struct

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R10,
                               UC_ARM_REG_R11, UC_ARM_REG_S0, UC_ARM_REG_S1, UC_ARM_REG_S2, UC_ARM_REG_S3,
                               UC_ARM_REG_SP)

from audit_aero15t_dtcm_startup import machine_bytes
from run_f767_goz_uart import EXIT, FLASH, SP, build_machine, load, read_symbols, store
from run_goz_g2t_irq_org import LISTING, LISTING_SHA


BIN_SHA = '5d61a34a2e54a3f4a3bf61de1a880bbb2a19f51f90dbd3550caefc15fec629ac'
HEX_SHA = '4a7c0447745ac734dd44341e787939ee64f9e280457740978912caabdda6f468'
RESET, INITIAL_SP = 0x08018628, 0x2007FFFC
INIT_CLOCK, ENABLE_FPU, RAM_INIT, INIT_FREQUENCY = 0x08018D60,0x080185AC,0x08019EA8,0x080191A4
FILL_ZEROS = 0x08013AA4
RAM_FIRST, RAM_END = 0x20000000, 0x200439C8
CPACR = 0xE000ED88
NATIVE_DIST2 = 0x08006204
CORE_ARGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
FLOAT_ARGS = (UC_ARM_REG_S0, UC_ARM_REG_S1, UC_ARM_REG_S2, UC_ARM_REG_S3)


def intel_hex(text):
    high = 0
    data = {}
    complete = False
    for line in text.splitlines():
        if not line.strip():
            continue
        assert not complete and line.startswith(':')
        row = bytes.fromhex(line[1:])
        count, address, kind = struct.unpack_from('>BHB',row)
        assert len(row) == count+5 and sum(row)%256 == 0
        payload = row[4:-1]
        if kind == 0:
            for i,value in enumerate(payload):
                destination = high+address+i
                assert destination not in data or data[destination] == value
                data[destination] = value
        elif kind == 1:
            assert count==address==0
            complete = True
        elif kind == 4:
            assert count==2 and address==0
            high = int.from_bytes(payload,'big')<<16
        else:
            assert kind==5 and count==4 and address==0
    assert complete and data
    return data


def bl_target(image, pc):
    first, second = struct.unpack_from('<HH',image,pc-FLASH)
    assert first&0xF800 == 0xF000 and second&0xD000 == 0xD000
    sign = (first>>10)&1
    j1, j2 = (second>>13)&1, (second>>11)&1
    bits = (sign<<24) | ((1^j1^sign)<<23) | ((1^j2^sign)<<22) | ((first&0x3FF)<<12) | ((second&0x7FF)<<1)
    return pc+4+bits-(sign<<25)


def read_archive(directory):
    binary = (directory/'G2T.bin').read_bytes()
    encoded = (directory/'G2T.hex').read_bytes()
    listing = LISTING.read_bytes()
    assert hashlib.sha256(binary).hexdigest()==BIN_SHA
    assert hashlib.sha256(encoded).hexdigest()==HEX_SHA
    assert hashlib.sha256(listing).hexdigest()==LISTING_SHA
    assert hashlib.sha256((directory/'G2T.lst').read_bytes()).hexdigest()==LISTING_SHA
    data = intel_hex(encoded.decode('ascii'))
    for address,value in data.items():
        assert FLASH <= address < FLASH+len(binary) and binary[address-FLASH]==value
    assert struct.unpack_from('<II',binary)==(INITIAL_SP,RESET|1)
    calls = [bl_target(binary,RESET+offset) for offset in (2,6,10,14)]
    assert calls == [INIT_CLOCK,ENABLE_FPU,RAM_INIT,INIT_FREQUENCY]
    assert bl_target(binary,RAM_INIT+10)==FILL_ZEROS
    assert struct.unpack_from('<II',binary,0x08019EBC-FLASH)==(RAM_FIRST,RAM_END)
    rows = {int(address,16):(opcode,operand) for address,opcode,operand in
            re.findall(r'^0x([\dA-Fa-f]+)\s+0x([\dA-Fa-f]+)[ \t]+(\S[^\r\n]*)',listing.decode('cp1251'),re.M)}
    for first,end in ((RESET,RESET+18),(ENABLE_FPU,ENABLE_FPU+52),(FILL_ZEROS,FILL_ZEROS+58),(RAM_INIT,RAM_INIT+28)):
        assert all(address in data for address in range(first,end))
        assert machine_bytes(rows,first,end)==binary[first-FLASH:end-FLASH],hex(first)
    return binary, calls, len(data)


def clear_ram(image):
    cpu = build_machine(image)
    cpu.reg_write(UC_ARM_REG_SP,INITIAL_SP)
    cpu.mem_write(RAM_FIRST,b'\xa7'*(RAM_END-RAM_FIRST+4))
    call = []
    writes = []

    def fill(machine,_address,_width,_):
        call.append((machine.reg_read(UC_ARM_REG_R11),machine.reg_read(UC_ARM_REG_R10)))

    def observe(_machine,_access,address,width,value,_):
        writes.append((address,width,value))

    cpu.hook_add(UC_HOOK_CODE,fill,begin=FILL_ZEROS,end=FILL_ZEROS)
    cpu.hook_add(UC_HOOK_MEM_WRITE,observe,begin=RAM_FIRST,end=RAM_END+3)
    cpu.emu_start(RAM_INIT|1,EXIT,count=350000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT and cpu.reg_read(UC_ARM_REG_SP)==INITIAL_SP
    assert call == [(RAM_FIRST,RAM_END)]
    assert writes == [(address,4,0) for address in range(RAM_FIRST,RAM_END,4)]
    assert bytes(cpu.mem_read(RAM_FIRST,RAM_END-RAM_FIRST))==bytes(RAM_END-RAM_FIRST)
    assert load(cpu,RAM_END)==0xA7A7A7A7
    return len(writes)


def enable_fpu(image):
    cpu = build_machine(image)
    cpu.reg_write(UC_ARM_REG_SP,INITIAL_SP)
    cpu.reg_write(UC_ARM_REG_FPSCR,0)
    store(cpu,CPACR,0)
    trace = []

    def observe(machine,access,address,width,value,_):
        if access==UC_MEM_READ:
            trace.append(('read',address,width,load(machine,address)))
        else:
            trace.append(('write',address,width,value))

    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,observe,begin=CPACR,end=CPACR+3)
    cpu.emu_start(ENABLE_FPU|1,EXIT,count=40)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT and cpu.reg_read(UC_ARM_REG_SP)==INITIAL_SP
    assert trace==[('read',CPACR,4,0),('write',CPACR,4,0x00F00000)]
    assert cpu.reg_read(UC_ARM_REG_FPSCR)==0x00C00000
    return trace, cpu.reg_read(UC_ARM_REG_FPSCR)


def check_arm_pascal_startup(folder):
    name = 'G2TMainVarLayoutProbe'
    image = (folder/(name+'.bin')).read_bytes()
    symbols = read_symbols(folder/(name+'.symbols.txt'))
    stack, reset = struct.unpack_from('<II',image)
    cpu = build_machine(image)
    cpu.reg_write(UC_ARM_REG_SP,stack)
    cpu.reg_write(UC_ARM_REG_FPSCR,0)
    store(cpu,CPACR,0)
    pc = symbols['PASCALMAIN']
    cpu.emu_start(reset,pc,count=300000)
    assert cpu.reg_read(UC_ARM_REG_PC)==pc and cpu.reg_read(UC_ARM_REG_SP)==stack
    assert load(cpu,CPACR)==0x00F00000
    fpscr = cpu.reg_read(UC_ARM_REG_FPSCR)
    assert fpscr==0
    return dict(binarySha256=hashlib.sha256(image).hexdigest(),fpscrAtPascalMain=hex(fpscr))


def check_dist2_abi(archive,folder):
    name = 'G2TPrimitiveProbe'
    image = (folder/(name+'.bin')).read_bytes()
    symbols = read_symbols(folder/(name+'.symbols.txt'))
    entry, = (address for symbol,address in symbols.items() if '_$$_DIST2$' in symbol)
    cases = ((3.0,4.0,0.0,0.0,5.0),(-1.0,10.0,2.0,6.0,5.0),(10.0,-3.0,13.0,-3.0,3.0))

    def as_word(value):
        return struct.unpack('<I',struct.pack('<f',value))[0]

    for data, function, accepted, unused in ((archive,NATIVE_DIST2,FLOAT_ARGS,CORE_ARGS),
                                              (image,entry,CORE_ARGS,FLOAT_ARGS)):
        for x1,y1,x2,y2,distance in cases:
            cpu = build_machine(data)
            cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
            cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
            cpu.reg_write(UC_ARM_REG_FPSCR,0x00C00000)
            for i,register in enumerate(unused):
                cpu.reg_write(register,as_word(80.0+2.0**i))
            for register,value in zip(accepted,(x1,y1,x2,y2),strict=True):
                cpu.reg_write(register,as_word(value))
            cpu.emu_start(function|1,EXIT,count=3000)
            assert cpu.reg_read(UC_ARM_REG_PC)==EXIT and cpu.reg_read(UC_ARM_REG_SP)==SP
            assert cpu.reg_read(accepted[0])==as_word(distance)
    return dict(armPascalSha256=hashlib.sha256(image).hexdigest(),nativeArguments='S0-S3',nativeResult='S0',
                armPascalArguments='R0-R3',armPascalResult='R0',casesPerBinary=len(cases))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path,help='Read-only directory containing the matching G2T.bin, G2T.hex and G2T.lst')
    parser.add_argument('--startup-probe',type=Path,help='Existing G2TMainVarLayoutProbe profile directory')
    parser.add_argument('--dist2-probe',type=Path,help='Existing G2TPrimitiveProbe profile directory')
    args = parser.parse_args()
    binary,calls,count = read_archive(args.archive)
    writes = clear_ram(binary)
    fpu,fpscr = enable_fpu(binary)
    report = dict(binarySha256=BIN_SHA,hexSha256=HEX_SHA,listingSha256=LISTING_SHA,hexBytes=count,
          reset=hex(RESET),stack=hex(INITIAL_SP),firstCalls=list(map(hex,calls)),
          clearStart=hex(RAM_FIRST),clearEndExclusive=hex(RAM_END),clearWords=writes,
          cpacrTrace=fpu,fpscrAfter=hex(fpscr))
    if args.startup_probe:
        report['armPascalStartup'] = check_arm_pascal_startup(args.startup_probe)
    if args.dist2_probe:
        report['dist2Abi'] = check_dist2_abi(binary,args.dist2_probe)
    print(json.dumps(report,indent=2))


if __name__ == '__main__':
    main()
