"""Audit the two verified fixed Shuttle flag guards and literal stores."""

import argparse
from dataclasses import dataclass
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


ROOT = Path(__file__).resolve().parents[1]
MAIN_STATUS = 0x2000F000
MARKER = 0x600D00B3


@dataclass(frozen=True)
class FlagProbe:
    alias: str
    bit: int
    path_suffix: str
    program: str
    guard_lines: tuple[int, ...]
    extract_opcode: str
    store_first: int
    store_end: int
    minimum_checkpoint: int

    @property
    def work(self):
        return ROOT / f'build/f767-shuttle-force-{self.path_suffix}'

    @property
    def mask(self):
        return 1 << self.bit

    @property
    def guard_seeds(self):
        return (0, self.mask, 0xFFFFFFFF & ~self.mask, 0xFFFFFFFF)

    @property
    def store_cases(self):
        return [(word, seed) for word in (0, 1, 2, 0x100, 0x101, 0xFFFF)
                for seed in (0xA55A1234 & ~self.mask, 0xA55A1234 | self.mask)]


PROBES = {
    'lift': FlagProbe('ForceLIFTBit', 23, 'lift', 'ShuttleForceLiftProbe',
                      (251, 326, 334, 342, 351, 360, 369, 516, 789, 804, 833),
                      'F3C251C0', 0x08006CDE, 0x08006CFA, 263),
    'move': FlagProbe('ForceMoveBit', 22, 'move', 'ShuttleForceMoveProbe', (263, 845, 948),
                      'F3C25180', 0x08006C82, 0x08006C9E, 315),
}


def run_archived(probe, rows, first, last, stops, seed, *, word=0):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    flash = 0x08005000
    cpu.mem_map(flash, 0x4000)
    cpu.mem_map(MAIN_STATUS, 0x1000)
    cpu.mem_write(first, machine_bytes(rows, first, last))
    symbol = ('F0002000', f'_{probe.alias}+0')
    for address in rows:
        if flash <= address < flash + 0x4000 and rows[address] == symbol:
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
            assert access == UC_MEM_READ and rows[address] == symbol, hex(address)
            return
        if access == UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(address, width), 'little')
        trace.append(('read' if access == UC_MEM_READ else 'write', address, width, value))

    cpu.hook_add(UC_HOOK_CODE, instruction)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory)
    cpu.emu_start(first | 1, 0, count=20)
    arrived, = reached
    return arrived, trace


def archive_oracles(probe):
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    lines = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in lines}
    exit_hit = re.search(r'^L_end__Trans485:\s+0x([0-9A-Fa-f]+)\b', source, re.M)
    exit_pc = int(exit_hit[1], 16)
    guards = []
    matches = re.findall(rf'^;uTranslate\.mpas, (\d+) ::\s+if {probe.alias}=0 then exit;\r?\n0x([0-9A-Fa-f]+)',
                         source, re.M)
    assert tuple(int(line) for line, _ in matches) == probe.guard_lines
    for line, first_text in matches:
        first = int(first_text, 16)
        assert rows[first + 2] == ('680A', 'LDR\tR2, [R1, #0]')
        assert rows[first + 4][0] == probe.extract_opcode
        assert rows[first + 8][1].startswith('CBNZ\tR1,')
        branch = first + 10
        assert rows[branch][1] == 'B\tL_end__Trans485'
        continue_pc = branch + len(rows[branch][0]) // 2
        for seed in probe.guard_seeds:
            target, trace = run_archived(probe, rows, first, continue_pc, (exit_pc, continue_pc), seed)
            assert target == (continue_pc if seed & probe.mask else exit_pc)
            assert trace == [('read', MAIN_STATUS, 4, seed)], trace
            guards.append({'line': int(line), 'seed': seed, 'first': hex(first), 'target': hex(target), 'trace': trace})
    stores = []
    for word, seed in probe.store_cases:
        target, trace = run_archived(probe, rows, probe.store_first, probe.store_end, (probe.store_end,), seed, word=word)
        expected = (seed & ~probe.mask) | (probe.mask if (word & 0xFF) == 1 else 0)
        assert trace == [('read', MAIN_STATUS, 4, seed), ('write', MAIN_STATUS, 4, expected)], trace
        stores.append({'word': word, 'seed': seed, 'target': hex(target), 'trace': trace})
    return guards, stores


def fixture(probe):
    input_dir = probe.work / 'inputs'
    input_dir.mkdir(parents=True, exist_ok=True)
    source = input_dir / (probe.program + '.mpas')
    paths = [input_dir / f'{name}.mpas' for name in ('uMainVar', 'uPerf', 'uTranslate')]
    owner, aliases = declarations()
    aliases = aliases.replace('implementation', f'    {probe.alias}:sbit at MainStatus.{probe.bit};\nimplementation')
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
  {GUARD.replace('ForceLIFTBit', probe.alias)}
  with ScopeProbe do begin Count:=73; end;
end;
procedure ApplyFlag(bval:Byte);
begin
  {PAIR.replace('ForceLIFTBit', probe.alias)}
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

    for index, seed in enumerate(probe.guard_seeds):
        call(index, seed, 'CheckGuard()')
        result('ScopeProbe.Count', 73 if seed & probe.mask else 13)
        result('MainVar.MainStatus', seed)
    for index, (word, seed) in enumerate(probe.store_cases, start=len(probe.guard_seeds)):
        statements.append(f'  RawChoice := ${word:04X};')
        call(index, seed, 'ApplyFlag(Byte(RawChoice))')
        result('MainVar.MainStatus', (seed & ~probe.mask) | (probe.mask if (word & 0xFF) == 1 else 0))
    write_fixture(source, '\n'.join([f'program {probe.program};', 'uses uMainVar, uPerf, uTranslate;',
                  f'var Results: array[0..{len(expected)}] of DWord;', '    RawChoice: Word;', 'begin', *statements,
                  f'  Results[{len(expected)}] := ${MARKER:08X};', '  while true do;', 'end.', '']))
    return source, paths, expected, starts, ends


def run_arm(probe, guards, stores):
    source, units, expected, starts, ends = fixture(probe)
    hashes = {path.name: sha(path) for path in (source, *units)}
    archive_trace = [item['trace'] for item in guards[:len(probe.guard_seeds)]] + [item['trace'] for item in stores]
    profiles = {}
    for profile in ('debug', 'release'):
        out = probe.work / profile
        result = apc.build(source, units, out, profile, target=TARGET.name, dtcm_layout=PROFILE)
        with patch.object(arm_trace, 'ADDRESS', MAIN_STATUS), patch.object(arm_trace, 'MARKER', MARKER):
            trace = arm_trace.execute(out, source, expected, starts, ends)
        assert trace == archive_trace, (profile, trace)
        profiles[profile] = {'binSha256': result['sha256'], 'trace': trace, 'values': expected,
            'disasmSha256': sha(out / (source.stem + '.disasm.txt'))}
    assert {path.name: sha(path) for path in (source, *units)} == hashes
    return {'sourceSha256': hashes, 'profiles': profiles, 'projectDiagnostic': import_project(minimum_line=probe.minimum_checkpoint)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only', action='store_true')
    parser.add_argument('--flag', choices=PROBES, default='lift')
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    probe = PROBES[args.flag]
    guards, stores = archive_oracles(probe)
    assert sha(LISTING) == LISTING_SHA and verify_snapshot(PROJECT) == snapshot
    result = {'hardwareTested': False, 'listingSha256': LISTING_SHA,
              'archivedGuards': guards, 'archivedStores': stores}
    if not args.archive_only:
        result.update(run_arm(probe, guards, stores))
    probe.work.mkdir(parents=True, exist_ok=True)
    output = 'archive-results.json' if args.archive_only else 'results.json'
    (probe.work / output).write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(len(guards), 'archived guard branches and', len(stores), 'archived stores matched')


if __name__ == '__main__':
    main()
