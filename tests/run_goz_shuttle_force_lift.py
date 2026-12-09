"""Audit the archived ForceLIFTBit predicate and literal stores in GOZ-Shuttle."""

import argparse
import json
from pathlib import Path
import re
import struct
from unittest.mock import patch

import apc
import run_goz_shuttle_outprog as arm_trace
from run_goz_shuttle_dtcm_profile import import_project, write_fixture
from test_goz_shuttle_dtcm import declarations
from test_goz_shuttle_force_lift import GUARD, PAIR

from arm_emulator import Uc
from audit_aero15t_dtcm_startup import machine_bytes
from audit_shuttle_mainvar import LISTING, LISTING_SHA, PROJECT, TARGET
from compat.corpus import sha, verify_snapshot
from compat.goz_shuttle_dtcm import PROFILE
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


WORK = Path(__file__).resolve().parents[1] / 'build/f767-shuttle-force-lift'
MAIN_STATUS = 0x2000F000
MASK = 1 << 23
MARKER = 0x600D00B3
GUARD_LINES = (251, 326, 334, 342, 351, 360, 369, 516, 789, 804, 833)
GUARD_SEEDS = (0, MASK, 0xFF7FFFFF, 0xFFFFFFFF)
STORE_CASES = [(word, seed) for word in (0, 1, 2, 0x100, 0x101, 0xFFFF)
               for seed in (0xA55A1234 & ~MASK, 0xA55A1234 | MASK)]


def run_archived(rows, first, last, stops, seed, *, word=0):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    flash = 0x08005000
    cpu.mem_map(flash, 0x4000)
    cpu.mem_map(MAIN_STATUS, 0x1000)
    cpu.mem_write(first, machine_bytes(rows, first, last))
    # The two tested storage paths each load the same literal through their PC-relative LDR.
    for address in rows:
        if flash <= address < flash + 0x4000 and rows[address] == ('F0002000', '_ForceLIFTBit+0'):
            cpu.mem_write(address, struct.pack('<I', MAIN_STATUS))
    cpu.mem_write(MAIN_STATUS, struct.pack('<I', seed))
    cpu.reg_write(UC_ARM_REG_R0, word)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    reached, trace = [], []

    def instruction(machine, address, _width, _user):
        if address in stops:
            reached.append(address)
            machine.emu_stop()

    def memory(machine, access, address, width, value, _):
        if flash <= address < flash + 0x4000:
            assert access == UC_MEM_READ and rows[address] == ('F0002000', '_ForceLIFTBit+0'), hex(address)
            return
        if access == UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(address, width), 'little')
        trace.append(('read' if access == UC_MEM_READ else 'write', address, width, value))

    cpu.hook_add(UC_HOOK_CODE, instruction)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory)
    cpu.emu_start(first | 1, 0, count=20)
    arrived, = reached
    return arrived, trace


def archive_oracles():
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    lines = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in lines}
    exit_hit = re.search(r'^L_end__Trans485:\s+0x([0-9A-Fa-f]+)\b', source, re.M)
    exit_pc = int(exit_hit[1], 16)
    guards = []
    matches = re.findall(r'^;uTranslate\.mpas, (\d+) ::\s+if ForceLIFTBit=0 then exit;\r?\n0x([0-9A-Fa-f]+)',
                         source, re.M)
    assert tuple(int(line) for line, _ in matches) == GUARD_LINES
    for line, first_text in matches:
        first = int(first_text, 16)
        assert rows[first + 2] == ('680A', 'LDR\tR2, [R1, #0]')
        assert rows[first + 4][0] == 'F3C251C0'
        assert rows[first + 8][1].startswith('CBNZ\tR1,')
        branch = first + 10
        assert rows[branch][1] == 'B\tL_end__Trans485'
        continue_pc = branch + len(rows[branch][0]) // 2
        for seed in GUARD_SEEDS:
            target, trace = run_archived(rows, first, continue_pc, (exit_pc, continue_pc), seed)
            assert target == (continue_pc if seed & MASK else exit_pc)
            assert trace == [('read', MAIN_STATUS, 4, seed)], trace
            guards.append({'line': int(line), 'seed': seed, 'first': hex(first), 'target': hex(target), 'trace': trace})
    stores = []
    for word, seed in STORE_CASES:
        target, trace = run_archived(rows, 0x08006CDE, 0x08006CFA, (0x08006CFA,), seed, word=word)
        expected = (seed & ~MASK) | (MASK if (word & 0xFF) == 1 else 0)
        assert trace == [('read', MAIN_STATUS, 4, seed), ('write', MAIN_STATUS, 4, expected)], trace
        stores.append({'word': word, 'seed': seed, 'target': hex(target), 'trace': trace})
    return guards, stores


def fixture():
    input_dir = WORK / 'inputs'
    input_dir.mkdir(parents=True, exist_ok=True)
    source = input_dir / 'ShuttleForceLiftProbe.mpas'
    paths = [input_dir / f'{name}.mpas' for name in ('uMainVar', 'uPerf', 'uTranslate')]
    owner, aliases = declarations()
    aliases = aliases.replace('implementation', '    ForceLIFTBit:sbit at MainStatus.23;\nimplementation')
    consumer = f'''unit uTranslate;
uses uPerf;
type TScopeProbe=record Count:Word; end;
var ScopeProbe:TScopeProbe;
procedure CheckGuard();
procedure ApplyFlag(bval:Byte);
implementation
procedure CheckGuard();
begin
  ScopeProbe.Count:=13;
  {GUARD}
  with ScopeProbe do begin Count:=73; end;
end;
procedure ApplyFlag(bval:Byte);
begin
  {PAIR}
end;
end.
'''
    for path, body in zip(paths, (owner, aliases, consumer), strict=True):
        write_fixture(path, body)
    expected, statements = [], []
    starts, ends = {}, {}

    def result(expression, value):
        statements.append(f'  Results[{len(expected)}] := {expression};')
        expected.append(value)

    def call(index, seed, statement):
        statements.append(f'  MainVar.MainStatus := ${seed:08X};')
        starts[len(expected)*4] = arm_trace.PHASE_START + index
        result(f'${starts[len(expected)*4]:08X}', starts[len(expected)*4])
        statements.append(f'  {statement};')
        ends[len(expected)*4] = arm_trace.PHASE_END + index
        result(f'${ends[len(expected)*4]:08X}', ends[len(expected)*4])

    for index, seed in enumerate(GUARD_SEEDS):
        call(index, seed, 'CheckGuard()')
        result('ScopeProbe.Count', 73 if seed & MASK else 13)
        result('MainVar.MainStatus', seed)
    for index, (word, seed) in enumerate(STORE_CASES, start=len(GUARD_SEEDS)):
        statements.append(f'  RawChoice := ${word:04X};')
        call(index, seed, 'ApplyFlag(Byte(RawChoice))')
        result('MainVar.MainStatus', (seed & ~MASK) | (MASK if (word & 0xFF) == 1 else 0))
    write_fixture(source, '\n'.join(['program ShuttleForceLiftProbe;', 'uses uMainVar, uPerf, uTranslate;',
                  f'var Results: array[0..{len(expected)}] of DWord;', '    RawChoice: Word;', 'begin', *statements,
                  f'  Results[{len(expected)}] := ${MARKER:08X};', '  while true do;', 'end.', '']))
    return source, paths, expected, starts, ends


def run_arm(guards, stores):
    source, units, expected, starts, ends = fixture()
    hashes = {path.name: sha(path) for path in (source, *units)}
    archive_trace = [item['trace'] for item in guards[:len(GUARD_SEEDS)]] + [item['trace'] for item in stores]
    profiles = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(source, units, out, profile, target=TARGET.name, dtcm_layout=PROFILE)
        with patch.object(arm_trace, 'ADDRESS', MAIN_STATUS), patch.object(arm_trace, 'MARKER', MARKER):
            trace = arm_trace.execute(out, source, expected, starts, ends)
        assert trace == archive_trace, (profile, trace)
        profiles[profile] = {'binSha256': result['sha256'], 'trace': trace, 'values': expected,
            'disasmSha256': sha(out / (source.stem + '.disasm.txt'))}
    assert {path.name: sha(path) for path in (source, *units)} == hashes
    return {'sourceSha256': hashes, 'profiles': profiles, 'projectDiagnostic': import_project(minimum_line=263)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only', action='store_true')
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    guards, stores = archive_oracles()
    assert sha(LISTING) == LISTING_SHA and verify_snapshot(PROJECT) == snapshot
    result = {'hardwareTested': False, 'listingSha256': LISTING_SHA,
              'archivedGuards': guards, 'archivedStores': stores}
    if not args.archive_only:
        result.update(run_arm(guards, stores))
    WORK.mkdir(parents=True, exist_ok=True)
    output = 'archive-results.json' if args.archive_only else 'results.json'
    (WORK / output).write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(len(guards), 'archived guard branches and', len(stores), 'archived stores matched')


if __name__ == '__main__':
    main()
