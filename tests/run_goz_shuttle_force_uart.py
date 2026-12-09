"""Audit the archived Shuttle ForceUARTBit branch and its fixed data effects."""

import argparse
import json
from pathlib import Path
import re
from unittest.mock import patch

import apc
import run_goz_shuttle_outprog as arm_trace
from run_goz_shuttle_dtcm_profile import import_project, write_fixture
from test_goz_shuttle_dtcm import declarations
from test_goz_shuttle_force_uart import BODY, CONSUMER

from audit_shuttle_mainvar import LISTING, LISTING_SHA, PROJECT, TARGET
from compat.corpus import sha, verify_snapshot
from compat.frontend import tokenize
from compat.goz_shuttle_dtcm import PROFILE
from run_goz_shuttle_jog_flag import execute
from unicorn import UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_R0


WORK = Path(__file__).resolve().parents[1] / 'build/f767-shuttle-force-uart'
MAIN_STATUS, INP_PHYS, INP_MASK, INP_USER = 0x2000F000, 0x2000F024, 0x2000F02C, 0x2000F030
MASK = 1 << 21
MARKER = 0x600D00B6
INPUTS = (0, 1, 2, 0x100, 0x101, 0xFFFF)
SEEDS = (0xA55A1234 & ~MASK, 0xA55A1234 | MASK)
PHYS_VALUE, MASK_VALUE, USER_VALUE = 0x1234ABCD, 0xD57FC901, 0x7ABCDEEF


def archive_oracles():
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    lines = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in lines}
    assert rows[0x0800C226] == ('F04F35FF', 'MOV\tR5, #-1')
    assert rows[0x0800C22C] == ('2500', 'MOVS\tR5, #0')
    program = (PROJECT / 'G3D.mpas').read_bytes().decode('cp1251')
    consumer = (PROJECT / 'uTranslate.mpas').read_bytes().decode('cp1251')

    def active(text):
        return [token.line for token in tokenize(text) if token.kind == 'id' and token.text.lower() == 'forceuartbit']

    assert not active(program) and active(consumer) == [650, 654]
    results = []
    start, end = 0x08006D3A, 0x08006D64
    for word in INPUTS:
        for seed in SEEDS:
            enabled = (word & 0xFF) == 1
            status = (seed & ~MASK) | (MASK if enabled else 0)
            target, writes = execute(rows, [(start, end)], (0x08006F74, 0x08006F78, 0x08006F7C, 0x08006F80),
                (end,), [(MAIN_STATUS, 4, seed), (INP_PHYS, 4, PHYS_VALUE), (INP_MASK, 4, MASK_VALUE),
                         (INP_USER, 4, USER_VALUE)], [(UC_ARM_REG_R0, word)])
            expected_writes = [('read', MAIN_STATUS, 4, seed), ('write', MAIN_STATUS, 4, status)]
            if enabled:
                expected_writes.extend([('write', INP_MASK, 4, 0), ('read', INP_PHYS, 4, PHYS_VALUE),
                                        ('write', INP_USER, 4, PHYS_VALUE)])
            assert target == end and writes == expected_writes, (word, seed, writes)
            guard_target, reads = execute(rows, [(0x0800C21C, 0x0800C226)], (0x0800C278,),
                (0x0800C226, 0x0800C22C), [(MAIN_STATUS, 4, status)])
            assert guard_target == (0x0800C226 if enabled else 0x0800C22C)
            assert reads == [('read', MAIN_STATUS, 4, status)]
            results.append({'word': word, 'seed': seed, 'branchTarget': hex(guard_target),
                            'storeTrace': writes, 'guardTrace': reads})
    return results


def fixture(archive):
    input_dir = WORK / 'inputs'
    input_dir.mkdir(parents=True, exist_ok=True)
    source = input_dir / 'ShuttleForceUARTProbe.mpas'
    paths = [input_dir / f'{name}.mpas' for name in ('uMainVar', 'uPerf', 'uTranslate')]
    owner, aliases = declarations()
    function = """function ReadForceMask():DWord;
begin
  if ForceUARTBit=1 then Result:=$FFFFFFFF else Result:=0;
end;
"""
    aliases = aliases.replace('implementation end.', '''    ForceUARTBit:sbit at MainStatus.21;
function ReadForceMask():DWord;
implementation
''' + function + 'end.')
    consumer = CONSUMER.replace('ProbeForce(bval:Byte)', 'ApplyForceUART(bval:Byte)').format(body=BODY)
    for path, body in zip(paths, (owner, aliases, consumer), strict=True):
        write_fixture(path, body)
    expected, statements = [], []
    starts, ends = {}, {}

    def result(expression, value):
        statements.append(f'  Results[{len(expected)}] := {expression};')
        expected.append(value)

    def mark(table, value):
        table[len(expected)*4] = value
        result(f'${value:08X}', value)

    for index, case in enumerate(archive):
        statements.extend([f'  MainVar.MainStatus := ${case["seed"]:08X};',
                           f'  InpUARTPhys := ${PHYS_VALUE:08X};', f'  InpUARTMask := ${MASK_VALUE:08X};',
                           f'  InpUARTUser := ${USER_VALUE:08X};', f'  RawChoice := ${case["word"]:04X};'])
        mark(starts, arm_trace.PHASE_START + index * 2)
        statements.append('  ApplyForceUART(Byte(RawChoice));')
        mark(ends, arm_trace.PHASE_END + index * 2)
        status = case['storeTrace'][1][3]
        enabled = bool(status & MASK)
        result('MainVar.MainStatus', status)
        result('InpUARTPhys', PHYS_VALUE)
        result('InpUARTMask', 0 if enabled else MASK_VALUE)
        result('InpUARTUser', PHYS_VALUE if enabled else USER_VALUE)
        mark(starts, arm_trace.PHASE_START + index * 2 + 1)
        statements.append('  MaskResult := ReadForceMask();')
        mark(ends, arm_trace.PHASE_END + index * 2 + 1)
        result('MaskResult', 0xFFFFFFFF if enabled else 0)
    write_fixture(source, '\n'.join(['program ShuttleForceUARTProbe;', 'uses uMainVar, uPerf, uTranslate;',
                  f'var Results: array[0..{len(expected)}] of DWord;', '    RawChoice: Word;',
                  '    MaskResult: DWord;', 'begin', *statements,
                  f'  Results[{len(expected)}] := ${MARKER:08X};', '  while true do;', 'end.', '']))
    return source, paths, expected, starts, ends


def run_arm(archive):
    source, units, expected, starts, ends = fixture(archive)
    hashes = {path.name: sha(path) for path in (source, *units)}
    trace = [item[key] for item in archive for key in ('storeTrace', 'guardTrace')]
    profiles = {}
    watch_memory = arm_trace.memory_event

    def observe(cpu, access, addr, width, value):
        if addr < INP_USER + 4 and addr + width > INP_PHYS:
            if access == UC_MEM_READ:
                value = int.from_bytes(cpu.mem_read(addr, width), 'little')
            return ('read' if access == UC_MEM_READ else 'write', addr, width, value)
        return watch_memory(cpu, access, addr, width, value)

    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(source, units, out, profile, target=TARGET.name, dtcm_layout=PROFILE)
        with (patch.object(arm_trace, 'ADDRESS', MAIN_STATUS), patch.object(arm_trace, 'MARKER', MARKER),
              patch.object(arm_trace, 'memory_event', observe)):
            actual = arm_trace.execute(out, source, expected, starts, ends)
        assert actual == trace, (profile, actual, trace)
        profiles[profile] = {'binSha256': result['sha256'], 'trace': actual, 'values': expected,
            'disasmSha256': sha(out / (source.stem + '.disasm.txt'))}
    assert {path.name: sha(path) for path in (source, *units)} == hashes
    return {'sourceSha256': hashes, 'profiles': profiles, 'projectDiagnostic': import_project(minimum_line=667)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only', action='store_true')
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    results = archive_oracles()
    assert sha(LISTING) == LISTING_SHA and verify_snapshot(PROJECT) == snapshot
    WORK.mkdir(parents=True, exist_ok=True)
    report = {'listingSha256': LISTING_SHA, 'hardwareTested': False, 'archive': results}
    if not args.archive_only:
        report.update(run_arm(results))
    filename = 'archive-results.json' if args.archive_only else 'results.json'
    (WORK / filename).write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(len(results), 'archived ForceUARTBit store and guard pairs matched')


if __name__ == '__main__':
    main()
