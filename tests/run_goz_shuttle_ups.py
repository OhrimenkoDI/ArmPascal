"""Compare three archived Shuttle OutProg stores with the qualified ARM sequence."""

import argparse
import json
from pathlib import Path
import re
import struct

import apc
import arm_emulator as arm
from audit_aero15t_dtcm_startup import machine_bytes
from audit_shuttle_mainvar import LISTING, LISTING_SHA, PROJECT, TARGET
from compat.corpus import sha, verify_snapshot
from compat.goz_shuttle_dtcm import PROFILE, WINDOW_START
from run_goz_shuttle_dtcm_profile import import_project
from run_goz_shuttle_outprog import ADDRESS, GUARDS, execute, fixtures, memory_event
from test_goz_shuttle_outprog import CONSUMER, TRIPLE, TRIPLE_ALIASES
from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


WORK = Path(__file__).resolve().parents[1] / 'build/f767-shuttle-ups-outprog'
CASES = tuple(0xA5F81234 | (pattern << 16) for pattern in range(8))


def expected_trace(initial):
    start_off = initial & ~(1 << 17)
    stop_on = start_off | (1 << 16)
    battery_off = stop_on & ~(1 << 18)
    return [('read', ADDRESS, 4, initial), ('write', ADDRESS, 4, start_off),
            ('read', ADDRESS, 4, start_off), ('write', ADDRESS, 4, stop_on),
            ('read', ADDRESS, 4, stop_on), ('write', ADDRESS, 4, battery_off)]


def archived_cases():
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    lines = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in lines}
    first, end, literal = 0x08006370, 0x0800638E, 0x080065BC
    for index, name in enumerate(('oxK1_Start', 'oxK2_Stop', 'oxK1_AKB')):
        assert rows[literal+index*4] == ('F0182000', f'_{name}+0')
    program = machine_bytes(rows, first, end)
    results = []
    for seed in CASES:
        cpu = arm.Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
        cpu.mem_map(first & ~0xFFF, 0x1000)
        cpu.mem_map(WINDOW_START, 0x1000)
        cpu.mem_write(first, program)
        cpu.mem_write(literal, struct.pack('<III', ADDRESS, ADDRESS, ADDRESS))
        cpu.mem_write(ADDRESS - 4, struct.pack('<III', GUARDS[0], seed, GUARDS[1]))
        cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
        trace = []

        def hook(machine, access, address, width, value, _):
            entry = memory_event(machine, access, address, width, value)
            if entry is not None:
                trace.append(entry)

        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, hook)
        cpu.emu_start(first | 1, end, count=20)
        assert trace == expected_trace(seed), trace
        assert struct.unpack('<III', cpu.mem_read(ADDRESS - 4, 12)) == (GUARDS[0], trace[-1][3], GUARDS[1])
        results.append(trace)
    return results


def arm_profiles(oracle):
    consumer = CONSUMER.replace('ClearOutProg()', 'ApplyOutProg()')
    source, units, expected, starts, ends = fixtures(work=WORK, program='ShuttleUPSOutProgProbe',
        aliases_input=TRIPLE_ALIASES, body=TRIPLE, consumer=consumer, statement='ApplyOutProg()',
        seeds=CASES, final_value=lambda value: expected_trace(value)[-1][3])
    hashes = {path.name: sha(path) for path in (source, *units)}
    profiles = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(source, units, out, profile, target=TARGET.name, dtcm_layout=PROFILE)
        trace = execute(out, source, expected, starts, ends)
        assert trace == oracle, (profile, trace)
        profiles[profile] = {'binSha256': result['sha256'], 'trace': trace, 'values': expected,
            'disasmSha256': sha(out / (source.stem + '.disasm.txt'))}
    assert {path.name: sha(path) for path in (source, *units)} == hashes
    return {'sourceSha256': hashes, 'profiles': profiles, 'projectDiagnostic': import_project(minimum_line=521)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only', action='store_true')
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    oracle = archived_cases()
    report = {'hardwareTested': False, 'listingSha256': LISTING_SHA, 'archivedMparm': oracle}
    if not args.archive_only:
        report.update(arm_profiles(oracle))
    assert sha(LISTING) == LISTING_SHA and verify_snapshot(PROJECT) == snapshot
    WORK.mkdir(parents=True, exist_ok=True)
    filename = 'archive-results.json' if args.archive_only else 'results.json'
    (WORK / filename).write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(len(CASES), 'seed cases x 6 word operations per checked image')


if __name__ == '__main__':
    main()
