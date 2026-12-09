"""Check Shuttle MainStatus.0 stores and audit the archived MainCycle read expression."""

from itertools import product
import json
from pathlib import Path
import re
import struct
from unittest.mock import patch

import apc
import arm_emulator as arm
from audit_aero15t_dtcm_startup import machine_bytes
from audit_shuttle_mainvar import LISTING, LISTING_SHA, PROJECT, TARGET
from compat.corpus import sha, verify_snapshot
from compat.goz_shuttle_dtcm import PROFILE, WINDOW_END, WINDOW_START
import run_f767_imported_ram_with_scope as phase
from run_goz_shuttle_dtcm_profile import import_project, write_fixture
from test_goz_shuttle_dtcm import declarations
from test_goz_shuttle_outprog import CONSUMER, WITH
from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


WORK = Path(__file__).resolve().parents[1] / 'build/f767-shuttle-main-status'
MAIN_STATUS, WIN_STATE, OUT_PROG = 0x2000F000, 0x2000F034, 0x2000F018
CASES = [(0xA55A00FE, 1), (0x5AA50011, 0), (0xFFFFFFFF, 1), (0x80000000, 0)]
MARKER = 0x600D00B2


def run_archived(rows, first, end, literals, initial):
    cpu = arm.Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    code_page = first & ~0xFFF
    cpu.mem_map(code_page, 0x2000)
    cpu.mem_map(WINDOW_START, 0x1000)
    cpu.mem_write(first, machine_bytes(rows, first, end))
    for address, expected in literals.items():
        opcode, operand = rows[address]
        assert operand.startswith('_')
        assert int.from_bytes(bytes.fromhex(opcode)[2:] + bytes.fromhex(opcode)[:2], 'big') == expected
        cpu.mem_write(address, struct.pack('<I', expected))
    for address, width, value in initial:
        cpu.mem_write(address, value.to_bytes(width, 'little'))
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    trace = []

    def hook(machine, access, address, width, value, _):
        if code_page <= address < code_page + 0x2000:
            assert access == UC_MEM_READ
            return
        if access == UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(address, width), 'little')
        trace.append(('read' if access == UC_MEM_READ else 'write', address, width, value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, hook)
    cpu.emu_start(first | 1, end, count=64)
    return trace


def archive_oracles():
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    lines = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in lines}
    stores = []
    for seed, bit in CASES:
        first, end = (0x08005FD2, 0x08005FDC) if bit else (0x08006010, 0x0800601A)
        trace = run_archived(rows, first, end, {0x08006274: MAIN_STATUS}, [(MAIN_STATUS, 4, seed)])
        assert trace == [('read', MAIN_STATUS, 4, seed), ('write', MAIN_STATUS, 4, (seed & ~1) | bit)]
        stores.append(trace)
    main_cycle = []
    literals = dict(zip((0x0800ED90, 0x0800EDA0, 0x0800ED98, 0x0800ED9C, 0x0800EDA4),
                        (MAIN_STATUS, MAIN_STATUS, WIN_STATE, WIN_STATE, OUT_PROG), strict=True))
    for s, m, p, k in product(range(2), repeat=4):
        status = 0x8C0055AA | (s << 25) | m
        win = 0xA400 | (p << 8) | (k << 9)
        out = 0xA55A00F3 | ((m ^ k) << 14)
        value = (out & ~(1 << 14)) | ((1 - s) * (1 - m) * (1 - p) * k << 14)
        trace = run_archived(rows, 0x0800EAAE, 0x0800EAF4, literals,
                             [(MAIN_STATUS, 4, status), (WIN_STATE, 2, win), (OUT_PROG, 4, out)])
        assert trace == [('read', MAIN_STATUS, 4, status), ('read', MAIN_STATUS, 4, status),
                         ('read', WIN_STATE, 2, win), ('read', WIN_STATE, 2, win),
                         ('read', OUT_PROG, 4, out), ('write', OUT_PROG, 4, value)], trace
        main_cycle.append({'inputs': [s, m, p, k], 'trace': trace})
    return stores, main_cycle


def fixture():
    folder = WORK / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / 'ShuttleMainStatusProbe.mpas'
    paths = [folder / f'{name}.mpas' for name in ('uMainVar', 'uPerf', 'uTranslate')]
    owner, aliases = declarations()
    aliases = aliases.replace('implementation', '    msManEmerStop:sbit at MainStatus.0;\nimplementation')
    consumer = CONSUMER.replace('ClearOutProg()', 'ApplyMainStatus(wantSet:Byte)')
    branches = ('if wantSet=1 then begin msManEmerStop:=1; exit; end; '
                'if wantSet=0 then begin msManEmerStop:=0; end; ' + WITH)
    for path, body in zip(paths, (owner, aliases, consumer.format(body=branches)), strict=True):
        write_fixture(path, body)
    expected, statements = [], []
    for index, (seed, bit) in enumerate(CASES):
        marker1, marker2 = phase.START + index, phase.STOP + index
        first = len(expected)
        statements.extend([f'  MainVar.MainStatus := ${seed:08X};',
                           f'  Results[{first}] := ${marker1:08X};',
                           f'  ApplyMainStatus({bit});',
                           f'  Results[{first+1}] := ${marker2:08X};',
                           f'  Results[{first+2}] := MainVar.MainStatus;'])
        expected.extend((marker1, marker2, (seed & ~1) | bit))
    write_fixture(source, '\n'.join(['program ShuttleMainStatusProbe;', 'uses uMainVar, uPerf, uTranslate;',
                  f'var Results: array[0..{len(expected)}] of DWord;', 'begin', *statements,
                  f'  Results[{len(expected)}] := ${MARKER:08X};', '  while true do;', 'end.', '']))
    return source, paths, expected


def main():
    snapshot = verify_snapshot(PROJECT)
    stores, main_cycle = archive_oracles()
    source, units, expected = fixture()
    hashes = {path.name: sha(path) for path in (source, *units)}
    report = {'hardwareTested': False, 'listingSha256': LISTING_SHA, 'sourceSha256': hashes,
              'archivedMparmStores': stores, 'archivedMainCycle': main_cycle, 'profiles': {}}
    archive_trace = [(op, 'flags', width, value) for case in stores for op, _, width, value in case]
    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(source, units, out, profile, target=TARGET.name, dtcm_layout=PROFILE)
        symbols = (out / (source.stem + '.symbols.txt')).read_text().splitlines()
        results, = (int(parts[0], 16) for line in symbols
                    if len(parts := line.split()) == 3 and parts[2].endswith('_$$_RESULTS'))
        with (patch.object(phase, 'CASES', CASES), phase.watch(arm, results, MAIN_STATUS) as trace,
              patch('compat.absolute_ram.WINDOW_END', WINDOW_END)):
            values, _ = arm.execute_target(out, source.stem, len(expected), MARKER, TARGET, inspect_dtcm=True)
        assert values == expected and trace == archive_trace, (values, trace)
        report['profiles'][profile] = {'binSha256': result['sha256'], 'trace': trace,
            'disasmSha256': sha(out / (source.stem + '.disasm.txt'))}
    report['projectDiagnostic'] = import_project()
    assert 'uTranslate.mpas(251,12)' in report['projectDiagnostic']
    assert verify_snapshot(PROJECT) == snapshot and sha(LISTING) == LISTING_SHA
    assert {path.name: sha(path) for path in (source, *units)} == hashes
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(len(CASES), 'status stores and', len(main_cycle), 'archived MainCycle truth-table cases passed')


if __name__ == '__main__':
    main()
