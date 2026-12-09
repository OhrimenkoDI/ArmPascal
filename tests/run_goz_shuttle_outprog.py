"""Compare GOZ-Shuttle's two archived OutProg clears with both ARM profiles."""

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
from run_goz_shuttle_dtcm_profile import import_project, write_fixture
from test_goz_shuttle_dtcm import declarations
from test_goz_shuttle_outprog import ALIASES, CONSUMER, PAIR, WITH
from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


WORK = Path(__file__).resolve().parents[1] / 'build/f767-shuttle-outprog'
ADDRESS = 0x2000F018
CASES = (0xFC000155, 0xFD5555AA, 0xFEAA55FF, 0xFFA55A3C)
GUARDS = (0x11221122, 0x54C321FE)
MARKER = 0x600D00B1
PHASE_START, PHASE_END = 0x40901000, 0x40902000


def expected_trace(seed):
    first = seed & ~(1 << 24)
    final = first & ~(1 << 25)
    return [('read', ADDRESS, 4, seed), ('write', ADDRESS, 4, first),
            ('read', ADDRESS, 4, first), ('write', ADDRESS, 4, final)]


def memory_event(cpu, access, address, width, value):
    read = access == UC_MEM_READ
    fixed_ram = address < ADDRESS + 8 and address + width > ADDRESS - 4
    peripheral = 0x40000000 <= address < 0x60000000 or 0xE0000000 <= address < 0xF0000000
    if not fixed_ram and not peripheral:
        return None
    if read:
        value = int.from_bytes(cpu.mem_read(address, width), 'little')
    return ('read' if read else 'write', address, width, value)


def archived_cases():
    assert sha(LISTING) == LISTING_SHA
    text = LISTING.read_text(encoding='cp1251')
    lines = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', text, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in lines}
    first, end, literal = 0x08005EEA, 0x08005EFE, 0x08005F3C
    assert rows[literal] == ('F0182000', '_DCDriveRight+0')
    assert rows[literal + 4] == ('F0182000', '_DCDriveLeft+0')
    program = machine_bytes(rows, first, end)
    results = []
    for seed in CASES:
        cpu = arm.Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
        cpu.mem_map(first & ~0xFFF, 0x1000)
        cpu.mem_map(WINDOW_START, 0x1000)
        cpu.mem_write(first, program)
        cpu.mem_write(literal, struct.pack('<II', ADDRESS, ADDRESS))
        cpu.mem_write(ADDRESS - 4, struct.pack('<III', GUARDS[0], seed, GUARDS[1]))
        cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
        trace = []

        def hook(machine, access, address, width, value, _):
            entry = memory_event(machine, access, address, width, value)
            if entry is not None:
                trace.append(entry)

        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, hook)
        cpu.emu_start(first | 1, end, count=16)
        assert trace == expected_trace(seed), trace
        assert struct.unpack('<III', cpu.mem_read(ADDRESS - 4, 12)) == (GUARDS[0], trace[-1][3], GUARDS[1])
        results.append(trace)
    return results


def fixtures(*, work=WORK, program='ShuttleOutProgProbe', aliases_input=ALIASES, body=PAIR,
             consumer=CONSUMER, statement='ClearOutProg()', seeds=CASES, final_value=None):
    folder = work / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / (program + '.mpas')
    paths = [folder / f'{name}.mpas' for name in ('uMainVar', 'uPerf', 'uTranslate')]
    owner, aliases = declarations()
    aliases = aliases.replace('implementation', aliases_input + 'implementation')
    for path, body in zip(paths, (owner, aliases, consumer.format(body=body + ' ' + WITH)), strict=True):
        write_fixture(path, body)
    expected, statements = [], []
    starts, ends = {}, {}

    def result(expression, value):
        statements.append(f'  Results[{len(expected)}] := {expression};')
        expected.append(value)

    statements.extend((f'  OutPhys := ${GUARDS[0]:08X};', f'  OutMask := ${GUARDS[1]:08X};'))
    for index, seed in enumerate(seeds):
        statements.append(f'  MainVar.OutProg := ${seed:08X};')
        starts[len(expected)*4] = PHASE_START + index
        result(f'${PHASE_START + index:08X}', PHASE_START + index)
        statements.append(f'  {statement};')
        ends[len(expected)*4] = PHASE_END + index
        result(f'${PHASE_END + index:08X}', PHASE_END + index)
        result('MainVar.OutProg', final_value(seed) if final_value is not None else (seed & ~0x03000000))
    result('OutPhys', GUARDS[0])
    result('OutMask', GUARDS[1])
    result('ScopeProbe.Count', 73)
    write_fixture(source, '\n'.join([f'program {program};', 'uses uMainVar, uPerf, uTranslate;',
                  f'var Results: array[0..{len(expected)}] of DWord;', 'begin', *statements,
                  f'  Results[{len(expected)}] := ${MARKER:08X};', '  while true do;', 'end.', '']))
    return source, paths, expected, starts, ends


def execute(out, source, expected, starts, ends):
    symbols = (out / (source.stem + '.symbols.txt')).read_text().splitlines()
    results, = (int(parts[0], 16) for line in symbols
                if len(parts := line.split()) == 3 and parts[2].endswith('_$$_RESULTS'))
    original = arm.Uc
    traces = []

    def factory(*args):
        cpu = original(*args)
        run = cpu.emu_start
        active = None

        def hook(machine, access, address, width, value, _):
            nonlocal active
            offset = address - results
            if access != UC_MEM_READ and width == 4:
                if starts.get(offset) == value:
                    assert active is None
                    active = []
                elif ends.get(offset) == value:
                    assert active is not None
                    traces.append(active)
                    active = None
            if active is not None:
                entry = memory_event(machine, access, address, width, value)
                if entry is not None:
                    active.append(entry)

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, hook)
            return run(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with (patch.object(arm, 'Uc', factory), patch('compat.absolute_ram.WINDOW_START', WINDOW_START),
          patch('compat.absolute_ram.WINDOW_END', WINDOW_END)):
        values, _ = arm.execute_target(out, source.stem, len(expected), MARKER, TARGET, inspect_dtcm=True)
    assert values == expected, values
    return traces


def main():
    snapshot = verify_snapshot(PROJECT)
    oracle = archived_cases()
    source, units, expected, starts, ends = fixtures()
    hashes = {path.name: sha(path) for path in (source, *units)}
    report = {'hardwareTested': False, 'listingSha256': LISTING_SHA, 'sourceSha256': hashes,
              'archivedMparm': oracle, 'profiles': {}}
    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(source, units, out, profile, target=TARGET.name, dtcm_layout=PROFILE)
        trace = execute(out, source, expected, starts, ends)
        assert trace == oracle, (profile, trace)
        report['profiles'][profile] = {'binSha256': result['sha256'], 'trace': trace,
            'disasmSha256': sha(out / (source.stem + '.disasm.txt'))}
    report['projectDiagnostic'] = import_project()
    assert verify_snapshot(PROJECT) == snapshot and sha(LISTING) == LISTING_SHA
    assert {path.name: sha(path) for path in (source, *units)} == hashes
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(len(CASES), 'seed cases x 4 exact word operations per profile;', report['projectDiagnostic'])


if __name__ == '__main__':
    main()
