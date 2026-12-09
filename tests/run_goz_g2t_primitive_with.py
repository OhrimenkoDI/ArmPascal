"""Trace both exact GOZ-G2T arPr[0] blocks in archived Thumb and ARM Pascal."""

import argparse
import hashlib
import re
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_S0, UC_ARM_REG_S1, UC_ARM_REG_S2, UC_ARM_REG_S3, UC_ARM_REG_SP)

import apc
from audit_aero15t_dtcm_startup import machine_bytes
from audit_goz_shuttle_arpr import f32, module
from compat import goz_g2t_primitive_with as proof, goz_window_compile_with as existing
from compat.corpus import verify_snapshot
from compat.frontend import tokenize
from run_dma_config import write
from run_f767_goz_uart import EXIT, FLASH, SP, build_machine, read_symbols, store
from run_goz_g2t_irq_org import LISTING, LISTING_SHA
from test_goz_g2t_primitive_with import PATHS, ROOT


WORK = apc.ROOT / 'build/goz-g2t-primitive-with'
NAME = 'G2TPrimitiveProbe'
ARRAY, FIELD = 0x20031A54, 0x2000D3DC
DIST = 0x08006204
LIBRARY = ((DIST,0x08006234),(0x0800A5E4,0x0800A6A8),(0x08008FDC,0x08009036),(0x080089C0,0x08008A54))
BLOCKS = ((0x0800FA66,0x0800FAE2), (0x0801022E,0x08010316))
BLOCK_PARTS = (BLOCKS[0],(BLOCKS[1][0],0x08010244),(0x080102AC,BLOCKS[1][1]))
VALUES = (((3.0,4.0,0.0,0.0),5.0), ((0.75,0.0,0.0,0.0),0.75), ((2.0,-5.0,2.0,-5.0),0.0),
          ((1.0,1.0,0.0,0.0),2**0.5), ((-1.0,10.0,2.0,6.0),5.0), ((0.0,-0.0,-0.0,0.0),0.0),
          ((-2.0,0.0,2.0,0.0),4.0), ((7.0,-7.0,10.0,-3.0),5.0))
DESTINATIONS = (4,8,12,16)
SOURCE_ORDERS = ((20,24,4,8),(4,8,20,24))


def native_code():
    data = LISTING.read_bytes()
    assert hashlib.sha256(data).hexdigest() == LISTING_SHA
    text = data.decode('cp1251')
    assert re.search(r'^0x20031A54\s+\[57344\]\s+_arPr\s*$',text,re.M)
    assert re.search(r'^0x2000D3DC\s+\[68\]\s+_FieldWindow\s*$',text,re.M)
    rows = {int(address,16):(opcode,operand) for address,opcode,operand in
            re.findall(r'^0x([\dA-Fa-f]+)\s+0x([\dA-Fa-f]+)[ \t]+(\S[^\r\n]*)',text,re.M)}
    image = bytearray(0x10800)
    for first,end in (*LIBRARY,*BLOCK_PARTS):
        image[first-FLASH:end-FLASH] = machine_bytes(rows,first,end)
    allowed = {ARRAY+offset for offset in (0,4,8,12,16,44,52)} | {FIELD+offset for offset in (4,8,20,24)} | {f32(0.2)}
    for first,end in BLOCK_PARTS:
        for pc in range(first,end,2):
            operation = rows.get(pc,(None,''))[1]
            match = re.fullmatch(r'LDR\s+R\d+,\s*\[PC, #(\d+)\]',operation)
            if match:
                address = ((pc+4)&~3)+int(match[1])
                raw = machine_bytes(rows,address,address+4)
                assert int.from_bytes(raw,'little') in allowed, (hex(address),rows[address])
                image[address-FLASH:address-FLASH+4] = raw
    return bytes(image)


def fixture():
    controller = module(PATHS[0])
    coordinates = PATHS[2].read_bytes().decode('cp1251')
    imports = PATHS[3].read_bytes().decode('cp1251')

    def code(source):
        return ' '.join(t.text for t in tokenize(source) if t.kind not in ('comment','space'))

    records = [code(re.search(rf'\b{name}\s*=\s*record\b.*?\bend;',coordinates,re.S|re.I)[0])
               for name in ('tPrimitive','tFieldWindow')]
    math = code(re.search(r'Function Dist2[^;]+;\s*var\b.*?\bend;',imports,re.S|re.I)[0])
    text = [f'program {NAME}; type',*records,'const sprLine=1;',
            'var arPr:array[0..1023] of tPrimitive; FieldWindow:tFieldWindow; '
            'AllFlags:DWord; CheckFlag:sbit at AllFlags.0;',math]
    for index,(first,scope) in enumerate(proof.verified_scopes(controller).items(),1):
        body = ' '.join(token.text for token in controller.tokens[first:scope.end+2])
        text.append(f'procedure StorePrimitive{index}; begin {body} CheckFlag:=1; end;')
    text.append('begin StorePrimitive1(); StorePrimitive2(); while true do; end.')
    return write(WORK/'inputs'/(NAME+'.mpas'),'\n'.join(text))


def compile_probes():
    source = fixture()

    def fixture_scopes(modules,_applied,target):
        assert target == proof.TARGET
        probe, = (m for m in modules if m.path==str(source))
        return {probe.path:proof.verified_scopes(probe)}

    for profile in ('debug','release'):
        with patch.object(existing,'verify_project',fixture_scopes):
            apc.build(source,[],WORK/profile,profile,target=proof.TARGET)


def observe(image,entry,stop,array,field,dist,coords,native,flag=None,symbols=None):
    cpu = build_machine(image,symbols)
    cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
    cpu.reg_write(UC_ARM_REG_FPSCR,0x00C00000)
    cpu.mem_write(array-4,b'\xa7'*116)
    cpu.mem_write(field,b'\x53'*68)
    for offset,value in coords.items():
        store(cpu,field+offset,value)
    if flag is not None:
        store(cpu,flag,0x5A5A0080)
    trace = []
    args = []

    def memory(machine,access,address,width,value,_):
        if access == UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(address,width),'little')
        canonical = ARRAY+address-array if array-4 <= address < array+112 else FIELD+address-field
        trace.append(('read' if access==UC_MEM_READ else 'write',canonical,width,value))

    def capture(machine,_address,_width,_):
        registers = ((UC_ARM_REG_S0,UC_ARM_REG_S1,UC_ARM_REG_S2,UC_ARM_REG_S3) if native else
                     (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3))
        args.append(tuple(machine.reg_read(reg) for reg in registers))

    for addr,size in ((array-4,116),(field,68)):
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=addr,end=addr+size-1)
    cpu.hook_add(UC_HOOK_CODE,capture,begin=dist,end=dist)
    cpu.emu_start(entry|1,stop,count=3000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop and cpu.reg_read(UC_ARM_REG_SP)==SP
    if flag is not None:
        assert int.from_bytes(cpu.mem_read(flag,4),'little') == 0x5A5A0081
    return trace,args,bytes(cpu.mem_read(array-4,116))


def cases():
    for index,order in enumerate(SOURCE_ORDERS):
        for values,length in VALUES:
            coords = dict(zip(SOURCE_ORDERS[0],map(f32,values),strict=True))
            writes = [('write',ARRAY,1,1)]
            for source,dest in zip(order,DESTINATIONS,strict=True):
                writes += [('read',FIELD+source,4,coords[source]),('write',ARRAY+dest,4,coords[source])]
            writes.append(('write',ARRAY+52,4,f32(0.2)))
            args = [tuple(coords[offset] for offset in order)]
            reads = [('read',ARRAY+offset,4,value) for offset,value in zip(DESTINATIONS,args[0],strict=True)]
            final = ('write',ARRAY+44,4,f32(length))
            expected_record = bytearray(b'\xa7'*116)
            for kind,address,width,value in writes+[final]:
                if kind=='write':
                    start = address-ARRAY+4
                    expected_record[start:start+width] = value.to_bytes(width,'little')
            yield index,coords,(writes,reads,final,args,bytes(expected_record))


def verify(archive_only):
    native = native_code()
    archive_orders = set()
    for count,(index,coords,(writes,reads,final,args,record)) in enumerate(cases(),1):
        entry,stop = BLOCKS[index]
        native_trace,native_args,native_record = observe(native,entry,stop,ARRAY,FIELD,DIST,coords,True)
        assert native_trace == writes+reads+[final], (index,coords,native_trace,writes+reads+[final])
        assert native_args==args and native_record==record
        archive_orders.add(tuple(address-ARRAY for _,address,_,_ in native_trace[10:-1]))
    print('archive',count,'matching cases; Dist2 argument reads',sorted(archive_orders),flush=True)
    if archive_only:
        return
    for profile in ('debug','release'):
        directory = WORK/profile
        image = (directory/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(directory/(NAME+'.symbols.txt'))
        prefix = f'P${NAME.upper()}'
        array,field,flag = (symbols[f'U_${prefix}_$$_{name}'] for name in ('ARPR','FIELDWINDOW','ALLFLAGS'))
        dist, = (address for name,address in symbols.items() if '_$$_DIST2$' in name)
        orders = set()
        for count,(index,coords,(writes,reads,final,args,record)) in enumerate(cases(),1):
            entry = symbols[f'{prefix}_$$_STOREPRIMITIVE{index+1}']
            trace,actual_args,actual_record = observe(image,entry,EXIT,array,field,dist,coords,False,flag,symbols)
            assert trace[:10]==writes and sorted(trace[10:-1])==sorted(reads) and trace[-1]==final, (profile,index,trace)
            assert actual_args==args and actual_record==record
            orders.add(tuple(address-ARRAY for _,address,_,_ in trace[10:-1]))
        print(profile,count,'matching cases; Dist2 argument reads',sorted(orders),hashlib.sha256(image).hexdigest(),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--compile',action='store_true')
    modes.add_argument('--compile-only',action='store_true')
    modes.add_argument('--archive-only',action='store_true')
    args = parser.parse_args()
    verify_snapshot(ROOT)
    if args.compile or args.compile_only:
        compile_probes()
    if not args.compile_only:
        verify(args.archive_only)
    verify_snapshot(ROOT)


if __name__ == '__main__':
    main()
