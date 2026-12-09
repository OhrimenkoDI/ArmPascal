"""Trace the two archived Shuttle writes to arPr[0] including the real Dist2."""

import json
from pathlib import Path
import re
import struct

from arm_emulator import Uc
from audit_aero15t_dtcm_startup import machine_bytes
from audit_shuttle_mainvar import LISTING, LISTING_SHA, PROJECT
from compat.callback_project import Module
from compat.corpus import sha, verify_snapshot
from compat.frontend import tokenize
from compat.project import read_source
from compat.records import record_definitions
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_S0, UC_ARM_REG_S1,
                               UC_ARM_REG_S2, UC_ARM_REG_S3, UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7)


WORK = Path(__file__).resolve().parents[1] / 'build/f767-shuttle-arpr'
FILES = [PROJECT / path for path in ('uMainCycle.mpas', 'Navi/uTrack.mpas',
                                    'Navi/uLighthouse.mpas', 'Libs/uLibProc.mpas')]
BLOCKS = [(0x08010EAA, 0x08010F26, 0x08010FE4, (4,8,12,16)),
          (0x08012052, 0x080120CE, 0x0801215C, (12,16,4,8))]
FIELD = 0x2000EA00
ARRAY = 0x200319C0
STACK = 0x20010000
ENABLE, ENABLE_END, RETURN = 0x08019CF8, 0x08019D2C, 0x08019D30
DIST = 0x080081B0
LIBRARY = [(DIST, 0x080081E0), (0x08012874, 0x08012938), (0x08007EC0, 0x08007F1A), (0x08004C38, 0x08004CCC)]
INPUTS = [((3.0,4.0,0.0,0.0),5.0), ((0.75,0.0,0.0,0.0),0.75),
          ((2.0,-5.0,2.0,-5.0),0.0), ((1.0,1.0,0.0,0.0),2**0.5)]
COORDS = (20,24,4,8)


def module(path):
    source, _ = read_source(path)
    return Module([token for token in tokenize(source) if token.kind not in ('comment', 'space')], str(path))


def source_contract():
    cycle, track, lighthouse, library = map(module, FILES)
    references = [i for i,key in enumerate(cycle.keys) if key == 'with']
    assert [cycle.tokens[i].line for i in references] == [1509, 2020]
    for index, fields in zip(references, (('x1','y1','x2','y2'), ('x2','y2','x1','y1'))):
        first = 'with arpr [ 0 ] do begin stylepr := sprline ;'.split()
        for field,coord in zip(fields, ('fieldwintargetx','fieldwintargety','fieldwinx','fieldwiny')):
            first.extend(f'{field} := fieldwindow . {coord} ;'.split())
        first.extend('kspeed := 0.2 ; len := dist2 ( x1 , y1 , x2 , y2 ) ; end ;'.split())
        assert cycle.keys[index:index+len(first)] == first
    array = 'arpr : array [ 0 .. cprimitivemaxcount - 1 ] of tprimitive ;'.split()
    assert any(track.public(i) and track.keys[i:i+len(array)] == array for i in track.declarations)
    assert 'ulighthouse' in {name for name,_ in track.imports}
    definitions = record_definitions(lighthouse.tokens, {})
    widths = {'byte':1, 'short':1, 'real':4}
    layouts = {}
    for name in ('tprimitive','tfieldwindow'):
        record, = (r for r in definitions if r['name'] == name and not r['packed'])
        layout = {}
        offset = 0
        for field, spec in record['fields'].items():
            if field:
                width = widths[spec[1]]
                offset = (offset+width-1) & -width
                layout[field] = (offset,width)
                offset += width
        layouts[name] = {'fields':layout, 'size':(offset+3) & -4}
    assert [layouts[name]['size'] for name in layouts] == [56, 68]
    assert layouts['tprimitive']['fields']['stylepr'] == (0,1)
    assert [layouts['tprimitive']['fields'][key] for key in ('x1','y1','x2','y2')] == [(i,4) for i in (4,8,12,16)]
    assert [layouts['tfieldwindow']['fields'][key] for key in ('fieldwintargetx','fieldwintargety','fieldwinx','fieldwiny')] == [(i,4) for i in COORDS]
    assert layouts['tprimitive']['fields']['len'] == (44,4) and layouts['tprimitive']['fields']['kspeed'] == (52,4)
    assert any(lighthouse.keys[i:i+4] == ['cprimitivemaxcount','=','1024',';'] for i in lighthouse.declarations)
    assert any(lighthouse.keys[i:i+4] == ['sprline','=','0x01',';'] for i in lighthouse.declarations)
    assert any(library.keys[i:i+3] == ['dist2','(','x0'] for i in library.declarations if library.public(i))
    return layouts


def f32(value):
    return struct.unpack('<I', struct.pack('<f', value))[0]


def machine_cases():
    source = LISTING.read_text(encoding='cp1251')
    ordinary = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in ordinary}
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base,size in ((0x08000000,0x20000), (0x2000E000,0x3000), (ARRAY & ~0xFFF,0x1000), (0xE000E000,0x2000)):
        cpu.mem_map(base,size)
    for start,end in ((ENABLE,ENABLE_END), *LIBRARY):
        cpu.mem_write(start, machine_bytes(rows,start,end))
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    cpu.reg_write(UC_ARM_REG_SP, STACK)
    cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
    cpu.emu_start(ENABLE | 1, RETURN, count=30)
    assert cpu.reg_read(UC_ARM_REG_FPSCR) == 0x00C00000
    events, call_args = [], []

    def accesses(machine,access,address,width,value,_):
        if not (FIELD <= address < FIELD+68 or ARRAY-4 <= address < ARRAY+112):
            return
        if access == UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(address,width),'little')
        events.append(('read' if access == UC_MEM_READ else 'write', address,width,value))

    def calls(machine,_pc,_width,_):
        args = tuple(machine.reg_read(reg) for reg in (UC_ARM_REG_S0,UC_ARM_REG_S1,UC_ARM_REG_S2,UC_ARM_REG_S3))
        call_args.append(args)

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,accesses)
    cpu.hook_add(UC_HOOK_CODE,calls,begin=DIST,end=DIST)
    traces = []
    for first,end,pool,order in BLOCKS:
        cpu.mem_write(first,machine_bytes(rows,first,end))
        destinations = [ARRAY+i for i in order]
        addresses = [ARRAY, FIELD+20, destinations[0], FIELD+24, destinations[1],
                     FIELD+4, destinations[2], FIELD+8, destinations[3], f32(0.2), ARRAY+52, ARRAY+44]
        for index,value in enumerate(addresses):
            opcode,_ = rows[pool+4*index]
            assert opcode == f'{value & 0xFFFF:04X}{value >> 16:04X}'
        cpu.mem_write(pool,struct.pack('<12I',*addresses))
        for values, expected_length in INPUTS:
            raw = tuple(map(f32,values))
            for offset,bits in zip(COORDS,raw):
                cpu.mem_write(FIELD+offset,struct.pack('<I',bits))
            cpu.mem_write(ARRAY-4,bytes((0xA7,))*116)
            events.clear()
            call_args.clear()
            cpu.reg_write(UC_ARM_REG_XPSR,1 << 24)
            cpu.emu_start(first | 1,end,count=1000)
            expected = [('write',ARRAY,1,1)]
            for offset,address,bits in zip(COORDS,destinations,raw):
                expected.extend([('read',FIELD+offset,4,bits),('write',address,4,bits)])
            expected.append(('write',ARRAY+52,4,f32(0.2)))
            coordinate_fields = dict(zip(destinations,raw))
            expected.extend(('read',ARRAY+offset,4,coordinate_fields[ARRAY+offset]) for offset in (4,8,12,16))
            actual_length = int.from_bytes(cpu.mem_read(ARRAY+44,4),'little')
            expected.append(('write',ARRAY+44,4,actual_length))
            assert events == expected, (hex(first), values, events)
            assert call_args == [tuple(coordinate_fields[ARRAY+offset] for offset in (4,8,12,16))]
            assert actual_length == f32(expected_length), (values,actual_length,f32(expected_length))
            unchanged = bytearray((0xA7,))*116
            for operation,address,width,value in expected:
                if operation == 'write':
                    index = address-ARRAY+4
                    unchanged[index:index+width] = value.to_bytes(width,'little')
            assert bytes(cpu.mem_read(ARRAY-4,116)) == unchanged
            traces.append({'entry':first, 'fieldWindow':raw, 'dist2Args':call_args[0],
                           'lengthBits':actual_length, 'referenceLengthBits':f32(expected_length), 'trace':events.copy()})
    return traces


def main():
    before = verify_snapshot(PROJECT)
    assert sha(LISTING) == LISTING_SHA
    files = {path.name:sha(path) for path in FILES}
    layouts = source_contract()
    traces = machine_cases()
    assert before == verify_snapshot(PROJECT) and sha(LISTING) == LISTING_SHA
    assert files == {path.name:sha(path) for path in FILES}
    WORK.mkdir(parents=True,exist_ok=True)
    (WORK/'archive.json').write_text(json.dumps({'sourceSha256':files,'layout':layouts, 'listingSha256':LISTING_SHA,
                                                'cases':traces,'hardwareTested':False},indent=2)+'\n',encoding='utf-8')
    print(f'{len(traces)} arPr[0] traces, {sum(len(row["trace"]) for row in traces)} accesses')


if __name__ == '__main__':
    main()
