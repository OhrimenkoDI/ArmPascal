"""Verify the shipped Shuttle LoadPG returns without reading or writing memory."""

import json
from pathlib import Path
import re
import struct

from arm_emulator import Uc
from audit_aero15t_dtcm_startup import machine_bytes
from audit_shuttle_mainvar import LISTING, LISTING_SHA, PROJECT
from compat.corpus import sha, verify_snapshot
from compat.frontend import tokenize
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7)


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/f767-shuttle-loadpg/audit.json'
SOURCE = PROJECT / 'uTranslate.mpas'
SOURCE_SHA = '2bd2b97ba9ddc19061c6777ec5597a71a9f6807c241e038b37fc9da13bff34ce'
ENTRY, EXIT = 0x080042B8, 0x080042BE
MS_TRACK_GO_ON = 0x2000F000
TRACK_SOLVE_50 = 0x20000000
STACK = 0x20011000
RETURN = 0x08004300
CASES = (0, 1, 2, 3, 10, 11, 0x8000, 0xFFFF)


def source_sites():
    assert sha(SOURCE) == SOURCE_SHA
    source = SOURCE.read_bytes().decode('cp1251')
    tokens = [token for token in tokenize(source) if token.kind not in ('comment', 'space')]
    keys = [token.text.lower() for token in tokens]
    signature = 'procedure loadpg ( dval : word ) ;'.split()
    prolog = signature + 'var i : integer ; begin exit ;'.split()
    starts = [i for i in range(len(keys)) if keys[i:i + len(signature)] == signature]
    assert len(starts) == 2, starts
    start = starts[-1]
    assert keys[start:start + len(prolog)] == prolog
    assert tokens[start + len(prolog) - 2].line == 996
    end = next(i for i in range(start, len(keys)) if keys[i:i+2] == ['procedure', 'commandinit'])
    assert keys[end-6:end] == ['end', ';', 'end', ';', 'end', ';']
    references = [i for i, key in enumerate(keys) if key == 'mstrackgoon']
    assert [tokens[i].line for i in references] == [1008, 1018, 1029, 1055, 1076, 1082]
    suffix = 'mstrackgoon := 0 ; tracksolve50 := 0 ;'.split()
    assert all(start < i < end and keys[i:i+len(suffix)] == suffix for i in references)
    return [tokens[i].line for i in references]


def archive_bytes():
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    ordinary = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in ordinary}
    start = source.index('\n_LoadPG:\n')
    end = source.index('; end of _LoadPG', start)
    assert '0x80042B8' in source[start:end] and 'uTranslate.mpas, 996' not in source[start:end]
    assert 'BL\t_LoadPG+0' in source and 'uTranslate.mpas, 621' in source
    data = machine_bytes(rows, ENTRY, EXIT)
    assert data == bytes.fromhex('89b009b07047')
    return data


def execute(data, dval):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base in (MS_TRACK_GO_ON, TRACK_SOLVE_50, STACK - 0x1000, ENTRY & ~0xFFF):
        cpu.mem_map(base, 0x1000)
    cpu.mem_write(ENTRY, data)
    cpu.mem_write(MS_TRACK_GO_ON, struct.pack('<I', 0xA55AFFFF))
    cpu.mem_write(TRACK_SOLVE_50, struct.pack('<I', 0xC33C3333))
    cpu.reg_write(UC_ARM_REG_R0, dval)
    cpu.reg_write(UC_ARM_REG_R1, 0x5555ABCD)
    cpu.reg_write(UC_ARM_REG_SP, STACK)
    cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    memory, stack_samples = [], []

    def accesses(_cpu, access, addr, width, value, _):
        memory.append((access, addr, width, value))

    def instruction(core, pc, _width, _):
        stack_samples.append((pc, core.reg_read(UC_ARM_REG_SP)))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, accesses)
    cpu.hook_add(UC_HOOK_CODE, instruction)
    cpu.emu_start(ENTRY | 1, RETURN, count=8)
    assert cpu.reg_read(UC_ARM_REG_PC) == RETURN
    assert cpu.reg_read(UC_ARM_REG_SP) == STACK
    assert cpu.reg_read(UC_ARM_REG_R0) == dval and cpu.reg_read(UC_ARM_REG_R1) == 0x5555ABCD
    assert not memory
    assert stack_samples == [(ENTRY, STACK), (ENTRY + 2, STACK - 36), (ENTRY + 4, STACK)]
    status = int.from_bytes(cpu.mem_read(MS_TRACK_GO_ON, 4), 'little')
    all_bits = int.from_bytes(cpu.mem_read(TRACK_SOLVE_50, 4), 'little')
    assert status == 0xA55AFFFF and all_bits == 0xC33C3333
    return {'dval': dval, 'codeAndStack': stack_samples, 'dataAccesses': memory,
            'mainStatus': status, 'allBits': all_bits}


def main():
    before = verify_snapshot(PROJECT)
    sites = source_sites()
    data = archive_bytes()
    cases = [execute(data, dval) for dval in CASES]
    assert before == verify_snapshot(PROJECT) and sha(SOURCE) == SOURCE_SHA and sha(LISTING) == LISTING_SHA
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({'sourceSha256': SOURCE_SHA, 'listingSha256': LISTING_SHA,
                               'unreachableStores': sites, 'machineCodeHex': data.hex(),
                               'cases': cases, 'hardwareTested': False}, indent=2) + '\n', encoding='utf-8')
    print(f'{len(cases)} archived calls, each with zero RAM/MMIO data accesses')


if __name__ == '__main__':
    main()
