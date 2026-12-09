"""Audit the archived Shuttle forced-mask branches and their fixed data effects."""

import argparse
from dataclasses import dataclass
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


ROOT = Path(__file__).resolve().parents[1]
MAIN_STATUS = 0x2000F000
MARKER = 0x600D00B6
INPUTS = (0, 1, 2, 0x100, 0x101, 0xFFFF)
SOURCE_VALUE, MASK_VALUE, USER_VALUE, OTHER_VALUE = 0x1234ABCD, 0xD57FC901, 0x7ABCDEEF, 0x8294C031


@dataclass(frozen=True)
class MaskProbe:
    alias: str
    bit: int
    stem: str
    suffix: str
    source: str
    mask_field: str
    user: str
    data_addresses: tuple[int, int, int]
    lines: tuple[int, int]
    branch: tuple[int, int]
    literals: tuple[int, int, int, int]
    guard: tuple[int, int, int, int]
    minimum_checkpoint: int
    other_source: tuple[str, int] | None = None

    @property
    def work(self):
        return ROOT / f'build/f767-shuttle-force-{self.suffix}'

    @property
    def bit_mask(self):
        return 1 << self.bit


PROBES = {
    'uart': MaskProbe('ForceUARTBit', 21, 'ForceUART', 'uart', 'InpUARTPhys', 'InpUARTMask', 'InpUARTUser',
                      (0x2000F024, 0x2000F02C, 0x2000F030), (650, 654), (0x08006D3A, 0x08006D64),
                      (0x08006F74, 0x08006F78, 0x08006F7C, 0x08006F80),
                      (0x0800C21C, 0x0800C226, 0x0800C22C, 0x0800C278), 667),
    'out': MaskProbe('ForceOutBit', 20, 'ForceOut', 'out', 'OutProg', 'OutMask', 'OutUser',
                     (0x2000F018, 0x2000F01C, 0x2000F020), (667, 671), (0x08006DA4, 0x08006DCE),
                     (0x08006F84, 0x08006F88, 0x08006F8C, 0x08006F90),
                     (0x0800BEF6, 0x0800BF00, 0x0800BF06, 0x0800BF94), 750, ('OutPhys', 0x2000F014)),
    'inp': MaskProbe('ForceInpBit', 19, 'ForceInp', 'inp', 'InpPhys', 'InpMask', 'InpUser',
                     (0x2000F004, 0x2000F00C, 0x2000F010), (750, 754), (0x0800714A, 0x08007174),
                     (0x080072EC, 0x080072F0, 0x080072F4, 0x080072F8),
                     (0x0800BEB2, 0x0800BEBC, 0x0800BEC2, 0x0800BF94), 797, ('InpProg', 0x2000F008)),
}


def archive_oracles(probe):
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    lines = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in lines}
    guard, when_set, when_clear, literal = probe.guard
    assert rows[when_set] == ('F04F35FF', 'MOV\tR5, #-1')
    assert rows[when_clear] == ('2500', 'MOVS\tR5, #0')
    source_address, mask_address, user_address = probe.data_addresses
    program = (PROJECT / 'G3D.mpas').read_bytes().decode('cp1251')
    consumer = (PROJECT / 'uTranslate.mpas').read_bytes().decode('cp1251')

    def active(text):
        return [token.line for token in tokenize(text) if token.kind == 'id' and token.text.lower() == probe.alias.lower()]

    assert not active(program) and active(consumer) == list(probe.lines)
    results = []
    start, end = probe.branch
    for word in INPUTS:
        for seed in (0xA55A1234 & ~probe.bit_mask, 0xA55A1234 | probe.bit_mask):
            enabled = (word & 0xFF) == 1
            status = (seed & ~probe.bit_mask) | (probe.bit_mask if enabled else 0)
            initial = [(MAIN_STATUS, 4, seed), (source_address, 4, SOURCE_VALUE), (mask_address, 4, MASK_VALUE),
                       (user_address, 4, USER_VALUE)]
            if probe.other_source:
                initial.append((probe.other_source[1], 4, OTHER_VALUE))
            target, writes = execute(rows, [(start, end)], probe.literals, (end,), initial, [(UC_ARM_REG_R0, word)])
            expected_writes = [('read', MAIN_STATUS, 4, seed), ('write', MAIN_STATUS, 4, status)]
            if enabled:
                expected_writes.extend([('write', mask_address, 4, 0), ('read', source_address, 4, SOURCE_VALUE),
                                        ('write', user_address, 4, SOURCE_VALUE)])
            assert target == end and writes == expected_writes, (word, seed, writes)
            guard_target, reads = execute(rows, [(guard, when_set)], (literal,), (when_set, when_clear), [(MAIN_STATUS, 4, status)])
            assert guard_target == (when_set if enabled else when_clear)
            assert reads == [('read', MAIN_STATUS, 4, status)]
            results.append({'word': word, 'seed': seed, 'branchTarget': hex(guard_target),
                            'storeTrace': writes, 'guardTrace': reads})
    return results


def fixture(probe, archive):
    input_dir = probe.work / 'inputs'
    input_dir.mkdir(parents=True, exist_ok=True)
    source = input_dir / f'Shuttle{probe.stem}Probe.mpas'
    paths = [input_dir / f'{name}.mpas' for name in ('uMainVar', 'uPerf', 'uTranslate')]
    owner, aliases = declarations()
    function = f"""function ReadForceMask():DWord;
begin
  if {probe.alias}=1 then Result:=$FFFFFFFF else Result:=0;
end;
"""
    aliases = aliases.replace('implementation end.', f'''    {probe.alias}:sbit at MainStatus.{probe.bit};
function ReadForceMask():DWord;
implementation
''' + function + 'end.')
    body = (BODY.replace('ForceUARTBit', probe.alias).replace('InpUARTPhys', probe.source)
            .replace('InpUARTMask', probe.mask_field).replace('InpUARTUser', probe.user))
    consumer = CONSUMER.replace('ProbeForce(bval:Byte)', f'Apply{probe.stem}(bval:Byte)').format(body=body)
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
                           f'  {probe.source} := ${SOURCE_VALUE:08X};', f'  {probe.mask_field} := ${MASK_VALUE:08X};',
                           f'  {probe.user} := ${USER_VALUE:08X};', f'  RawChoice := ${case["word"]:04X};'])
        if probe.other_source:
            statements.append(f'  {probe.other_source[0]} := ${OTHER_VALUE:08X};')
        mark(starts, arm_trace.PHASE_START + index * 2)
        statements.append(f'  Apply{probe.stem}(Byte(RawChoice));')
        mark(ends, arm_trace.PHASE_END + index * 2)
        status = case['storeTrace'][1][3]
        enabled = bool(status & probe.bit_mask)
        result('MainVar.MainStatus', status)
        result(probe.source, SOURCE_VALUE)
        result(probe.mask_field, 0 if enabled else MASK_VALUE)
        result(probe.user, SOURCE_VALUE if enabled else USER_VALUE)
        if probe.other_source:
            result(probe.other_source[0], OTHER_VALUE)
        mark(starts, arm_trace.PHASE_START + index * 2 + 1)
        statements.append('  MaskResult := ReadForceMask();')
        mark(ends, arm_trace.PHASE_END + index * 2 + 1)
        result('MaskResult', 0xFFFFFFFF if enabled else 0)
    write_fixture(source, '\n'.join([f'program Shuttle{probe.stem}Probe;', 'uses uMainVar, uPerf, uTranslate;',
                  f'var Results: array[0..{len(expected)}] of DWord;', '    RawChoice: Word;',
                  '    MaskResult: DWord;', 'begin', *statements,
                  f'  Results[{len(expected)}] := ${MARKER:08X};', '  while true do;', 'end.', '']))
    return source, paths, expected, starts, ends


def run_arm(probe, archive):
    source, units, expected, starts, ends = fixture(probe, archive)
    hashes = {path.name: sha(path) for path in (source, *units)}
    trace = [item[key] for item in archive for key in ('storeTrace', 'guardTrace')]
    profiles = {}
    watch_memory = arm_trace.memory_event
    low, high = min(probe.data_addresses), max(probe.data_addresses) + 4
    if probe.other_source:
        low = min(low, probe.other_source[1])
        high = max(high, probe.other_source[1] + 4)

    def observe(cpu, access, addr, width, value):
        if addr < high and addr + width > low:
            if access == UC_MEM_READ:
                value = int.from_bytes(cpu.mem_read(addr, width), 'little')
            return ('read' if access == UC_MEM_READ else 'write', addr, width, value)
        return watch_memory(cpu, access, addr, width, value)

    for profile in ('debug', 'release'):
        out = probe.work / profile
        result = apc.build(source, units, out, profile, target=TARGET.name, dtcm_layout=PROFILE)
        with (patch.object(arm_trace, 'ADDRESS', MAIN_STATUS), patch.object(arm_trace, 'MARKER', MARKER),
              patch.object(arm_trace, 'memory_event', observe)):
            actual = arm_trace.execute(out, source, expected, starts, ends)
        assert actual == trace, (profile, actual, trace)
        profiles[profile] = {'binSha256': result['sha256'], 'trace': actual, 'values': expected,
            'disasmSha256': sha(out / (source.stem + '.disasm.txt'))}
    assert {path.name: sha(path) for path in (source, *units)} == hashes
    return {'sourceSha256': hashes, 'profiles': profiles, 'projectDiagnostic': import_project(minimum_line=probe.minimum_checkpoint)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only', action='store_true')
    parser.add_argument('--flag', choices=PROBES, default='uart')
    args = parser.parse_args()
    if args.flag == 'inp' and not args.archive_only:
        parser.error('ForceInpBit currently has an archived comparison only')
    probe = PROBES[args.flag]
    snapshot = verify_snapshot(PROJECT)
    results = archive_oracles(probe)
    assert sha(LISTING) == LISTING_SHA and verify_snapshot(PROJECT) == snapshot
    probe.work.mkdir(parents=True, exist_ok=True)
    report = {'listingSha256': LISTING_SHA, 'hardwareTested': False, 'archive': results}
    if not args.archive_only:
        report.update(run_arm(probe, results))
    filename = 'archive-results.json' if args.archive_only else 'results.json'
    (probe.work / filename).write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(len(results), f'archived {probe.alias} store and guard pairs matched')


if __name__ == '__main__':
    main()
