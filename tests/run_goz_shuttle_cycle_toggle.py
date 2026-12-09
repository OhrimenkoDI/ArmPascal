"""Verify the archived Shuttle sCycleRunEn toggle with two separate RAM reads."""

import argparse
import json
from pathlib import Path
import re
import struct
from unittest.mock import patch

import apc
import run_goz_shuttle_outprog as arm_trace
from run_goz_shuttle_dtcm_profile import import_project, write_fixture
from test_goz_shuttle_cycle_toggle import BODY, CONSUMER
from test_goz_shuttle_dtcm import declarations

from arm_emulator import Uc
from audit_aero15t_dtcm_startup import machine_bytes
from audit_shuttle_mainvar import LISTING, LISTING_SHA, PROJECT, TARGET
from compat.corpus import sha, verify_snapshot
from compat.frontend import tokenize
from compat.goz_shuttle_dtcm import PROFILE
from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


WORK = Path(__file__).resolve().parents[1] / 'build/f767-shuttle-cycle-toggle'
STATUS = 0x2000F000
MASK = 1 << 16
MARKER = 0x600D00B7
CASES = [(0, None), (MASK, None), (0xFFFEFFFF, None), (0xFFFFFFFF, None),
         (0xA55A1234, 0xFEDFAAAA), (0xA55B1234, 0x7FEA5555),
         (0xA55A1234, 0x10240080), (0xA55B1234, 0x13250081)]


def expected_trace(first, replacement):
    second = first if replacement is None else replacement
    value = (second & ~MASK) | ((first ^ MASK) & MASK)
    return [('read', STATUS, 4, first), ('read', STATUS, 4, second), ('write', STATUS, 4, value)]


def capture(cpu, access, addr, width, value, trace, replacement):
    if access == UC_MEM_READ:
        if addr == STATUS and width == 4 and len(trace) == 1 and replacement is not None:
            cpu.mem_write(addr, struct.pack('<I', replacement))
        value = int.from_bytes(cpu.mem_read(addr, width), 'little')
    trace.append(('read' if access == UC_MEM_READ else 'write', addr, width, value))


def archive_oracles():
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    lines = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in lines}
    first, end, literal = 0x08007384, 0x08007398, 0x08007648
    assert rows[literal] == ('F0002000', '_sCycleRunEn+0')
    assert rows[0x08007386][1].startswith('LDR\t') and rows[0x08007390][1].startswith('LDR\t')
    assert rows[0x0800738C][1] == 'EOR\tR2, R1, #1'
    assert rows[0x08007392][0] == 'F3624110' and rows[0x08007396][1] == 'STR\tR1, [R3, #0]'
    assert rows[0x08007380][1] == 'BL\t_SetSpeedLift+0' and rows[end][1] == 'B\tL_end__Trans485'
    text = (PROJECT / 'uTranslate.mpas').read_bytes().decode('cp1251')
    tokens = [token for token in tokenize(text) if token.kind not in ('comment', 'space')]
    names = [token.text.lower() for token in tokens]
    positions = [i for i, key in enumerate(names) if key == 'scyclerunen']
    assert len(positions) == 2 and tokens[positions[0]].line == tokens[positions[1]].line == 797
    assert names[positions[0]:positions[0]+7] == ['scyclerunen', ':=', 'not', 'scyclerunen', ';', 'exit', ';']
    result = []
    for seed, replacement in CASES:
        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
        cpu.mem_map(first & ~0xFFF, 0x1000)
        cpu.mem_map(STATUS, 0x1000)
        cpu.mem_write(first, machine_bytes(rows, first, end))
        cpu.mem_write(literal, struct.pack('<I', STATUS))
        cpu.mem_write(STATUS, struct.pack('<I', seed))
        cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
        trace = []

        def hook(machine, access, addr, width, value, _):
            if addr == literal:
                assert access == UC_MEM_READ and width == 4
                return
            capture(machine, access, addr, width, value, trace, replacement)

        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, hook)
        cpu.emu_start(first | 1, end, count=10)
        assert trace == expected_trace(seed, replacement), (seed, replacement, trace)
        assert int.from_bytes(cpu.mem_read(STATUS, 4), 'little') == trace[-1][3]
        result.append({'seed': seed, 'secondReadOverride': replacement, 'trace': trace})
    return result


def fixture(archive):
    input_dir = WORK / 'inputs'
    input_dir.mkdir(parents=True, exist_ok=True)
    source = input_dir / 'ShuttleCycleToggleProbe.mpas'
    paths = [input_dir / f'{name}.mpas' for name in ('uMainVar', 'uPerf', 'uTranslate')]
    owner, aliases = declarations()
    aliases = aliases.replace('implementation', '    sCycleRunEn:sbit at MainStatus.16;\nimplementation')
    for path, body in zip(paths, (owner, aliases, CONSUMER.format(body=BODY)), strict=True):
        write_fixture(path, body)
    expected, statements = [], []
    starts, ends = {}, {}

    def result(expression, value):
        statements.append(f'  Results[{len(expected)}] := {expression};')
        expected.append(value)

    for index, case in enumerate(archive):
        statements.append(f'  MainVar.MainStatus := ${case["seed"]:08X};')
        begin, end = arm_trace.PHASE_START + index, arm_trace.PHASE_END + index
        starts[len(expected)*4] = begin
        result(f'${begin:08X}', begin)
        statements.append('  ToggleCycle();')
        ends[len(expected)*4] = end
        result(f'${end:08X}', end)
        result('MainVar.MainStatus', case['trace'][-1][3])
        result('ScopeProbe.Count', 73)
    write_fixture(source, '\n'.join(['program ShuttleCycleToggleProbe;', 'uses uMainVar, uPerf, uTranslate;',
                  f'var Results: array[0..{len(expected)}] of DWord;', 'begin', *statements,
                  f'  Results[{len(expected)}] := ${MARKER:08X};', '  while true do;', 'end.', '']))
    return source, paths, expected, starts, ends


def run_arm(archive):
    source, units, expected, starts, ends = fixture(archive)
    hashes = {path.name: sha(path) for path in (source, *units)}
    profiles = {}
    watch_memory = arm_trace.memory_event

    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(source, units, out, profile, target=TARGET.name, dtcm_layout=PROFILE)
        case_index = 0
        observed_case = []

        def observe(cpu, access, addr, width, value):
            nonlocal case_index, observed_case
            if addr != STATUS:
                return watch_memory(cpu, access, addr, width, value)
            case = archive[case_index]
            capture(cpu, access, addr, width, value, observed_case, case['secondReadOverride'])
            event = observed_case[-1]
            if access != UC_MEM_READ:
                assert observed_case == case['trace']
                case_index += 1
                observed_case = []
            return event

        with (patch.object(arm_trace, 'ADDRESS', STATUS), patch.object(arm_trace, 'MARKER', MARKER),
              patch.object(arm_trace, 'memory_event', observe)):
            trace = arm_trace.execute(out, source, expected, starts, ends)
        assert case_index == len(archive) and not observed_case
        assert trace == [case['trace'] for case in archive], (profile, trace)
        profiles[profile] = {'binSha256': result['sha256'], 'trace': trace, 'values': expected,
            'disasmSha256': sha(out / (source.stem + '.disasm.txt'))}
    assert {path.name: sha(path) for path in (source, *units)} == hashes
    return {'sourceSha256': hashes, 'profiles': profiles, 'projectDiagnostic': import_project(minimum_line=824)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only', action='store_true')
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    archive = archive_oracles()
    assert sha(LISTING) == LISTING_SHA and verify_snapshot(PROJECT) == snapshot
    WORK.mkdir(parents=True, exist_ok=True)
    report = {'listingSha256': LISTING_SHA, 'hardwareTested': False, 'archive': archive}
    if not args.archive_only:
        report.update(run_arm(archive))
    filename = 'archive-results.json' if args.archive_only else 'results.json'
    (WORK / filename).write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(len(archive), 'archived toggle cases with two reads and one store matched')


if __name__ == '__main__':
    main()
