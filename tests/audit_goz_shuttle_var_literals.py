"""Check archived Shuttle VAR literal construction and TestFirstStr accesses."""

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
from compat.literals import constant_string
from compat.project import read_source
from compat.sbit_bindings import named_with_scopes
from compat.sbit_calls import argument_spans
from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7)


WORK = Path(__file__).resolve().parents[1] / 'build/f767-shuttle-var-literals'
SOURCE = PROJECT / 'uTranslate.mpas'
MATCHER = PROJECT / 'Libs/uLibProc.mpas'
CALLEE, CALLEE_END, RETURN = 0x08001F5C, 0x08001FA2, 0x08001FA4
STACK, OFFSET, ARH = 0x20010000, 635, 0x20042EA8
TEMP = STACK + OFFSET
ROUTES = ((96, b'EHLO!'), (107, b'GETSTS'), (185, b'PRGLOAD'), (504, b'SETRSSI='))


def source_sites():
    source, _ = read_source(SOURCE)
    module = Module([t for t in tokenize(source) if t.kind not in ('comment', 'space')], str(SOURCE))
    scopes = named_with_scopes(module)
    assert [(module.tokens[a].line, module.tokens[b].line) for a,b in scopes] == [(274,279), (917,922)]
    calls = {name: [] for name in ('testfirststr', 'cmd', 'sendbufheadcrc32')}
    for i, key in enumerate(module.keys):
        if key not in calls or module.keys[i+1:i+2] != ['('] or module.keys[i-1] in ('function', 'procedure'):
            continue
        argument_literals = [constant_string(module.tokens[a:b]) for a,b in argument_spans(module.keys,i+1)
                             if b==a+1 and module.tokens[a].kind=='literal']
        assert not any(start <= i <= end for start,end in scopes)
        calls[key].append((module.tokens[i].line, [len(value) for value in argument_literals]))
    assert len(calls['testfirststr']) == 67 and len(calls['cmd']) == 57
    assert calls['sendbufheadcrc32'] == [(221, []), (245, [])]
    for line, literal in ROUTES:
        assert (line, [len(literal)]) in calls['testfirststr']
    return calls


def cases():
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    ordinary = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in ordinary}
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base,size in ((0x08000000, 0x10000), (STACK-0x1000, 0x2000), (ARH & ~0xFFF, 0x1000)):
        cpu.mem_map(base,size)
    cpu.mem_write(CALLEE, machine_bytes(rows, CALLEE, CALLEE_END))
    assert rows[0x08001F76][1] == 'LDRB\tR4, [R3, #0]'
    assert rows[0x08001F78][1] == 'LDRB\tR3, [R5, #0]'
    trace = []

    def memory(machine, access, addr, width, value, _):
        if not (TEMP-1 <= addr < TEMP+16 or ARH <= addr < ARH+16):
            return
        if access == UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(addr, width), 'little')
        trace.append(('read' if access == UC_MEM_READ else 'write', addr, width, value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory)
    report = []
    for line, literal in ROUTES:
        start = source.index(f';uTranslate.mpas, {line} ::')
        block = source[start:source.index('\n;uTranslate.mpas, ', start)]
        call_rows = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x[0-9A-Fa-f]+[ \t]+(\S[^\r\n]*)', block, re.M)
        first = int(call_rows[0][0], 16)
        call = next(int(addr, 16) for addr, op in call_rows if op == 'BL\t_TestFirstStr+0')
        cpu.mem_write(first, machine_bytes(rows, first, call))
        load = next((int(addr, 16), op) for addr, op in call_rows if op.startswith('LDR\tR2, [PC, #'))
        offset = int(re.search(r'#(\d+)', load[1])[1])
        pool = ((load[0] + 4) & ~3) + offset
        assert rows[pool] == ('2EA82004', 'uTranslate_Arh+0')
        cpu.mem_write(pool, struct.pack('<I', ARH))
        fixtures = (literal, b'?' + literal[1:], literal[:-1] + b'?', literal + b'Tail')
        for payload in fixtures:
            trace.clear()
            cpu.mem_write(TEMP-1, bytes((0xA7,))*17)
            cpu.mem_write(ARH, payload + bytes((0xA7,))*(16-len(payload)))
            cpu.reg_write(UC_ARM_REG_SP, STACK)
            cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
            cpu.emu_start(first | 1, call, count=35)
            assert tuple(cpu.reg_read(register) for register in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)) == (
                len(literal), TEMP, ARH)
            assert trace == [('write', TEMP+i, 1, byte) for i,byte in enumerate(literal+b'\0')], trace
            writes = trace.copy()
            trace.clear()
            cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
            cpu.emu_start(CALLEE | 1, RETURN, count=300)
            matches = payload[:len(literal)] == literal
            assert cpu.reg_read(UC_ARM_REG_R0) == (0xFFFFFFFF if matches else 0)
            assert cpu.reg_read(UC_ARM_REG_SP) == STACK
            reads = [event for i,(wanted,actual) in enumerate(zip(literal,payload))
                     for event in (('read', ARH+i, 1, actual), ('read', TEMP+i, 1, wanted))]
            assert trace == reads, (line, payload, trace)
            assert bytes(cpu.mem_read(TEMP-1, len(literal)+3)) == b'\xA7'+literal+b'\0\xA7'
            report.append({'line': line, 'literal': literal.decode('ascii'), 'payload': payload.decode('ascii'),
                           'matches': matches, 'callerAccesses': writes, 'calleeAccesses': reads})
    return report


def main():
    before = verify_snapshot(PROJECT)
    sites = source_sites()
    traces = cases()
    assert before == verify_snapshot(PROJECT) and sha(LISTING) == LISTING_SHA
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / 'archive.json').write_text(json.dumps({'listingSha256': LISTING_SHA,
        'sourceSha256': sha(SOURCE), 'matcherSha256': sha(MATCHER), 'sites': sites,
        'cases': traces, 'hardwareTested': False}, indent=2) + '\n', encoding='utf-8')
    print(f'{len(traces)} archived VAR literal cases passed')


if __name__ == '__main__':
    main()
