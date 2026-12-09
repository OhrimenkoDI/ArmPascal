"""Compare the three archived Shuttle direction writes with both ARM profiles."""

import argparse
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
from compat.goz_shuttle_dtcm import PROFILE
from compat.project import read_source
from run_goz_shuttle_dtcm_profile import import_project, write_fixture
from test_goz_shuttle_directions import BODY, CONSUMER, DRIVE, RECORD, TIMER
from test_goz_shuttle_dtcm import declarations
from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7


WORK = Path(__file__).resolve().parents[1] / 'build/f767-shuttle-directions'
SOURCE = PROJECT / 'Navi/uDriveFunMit.mpas'
ROUTES = (
    ('srdLift', 'DIRLift',  0x080074B4, 0x08007660, 0x2000B986, 0x40020014, 15, 0, 'F36331CF'),
    ('srdL',    'DIRLeft',  0x08007744, 0x0800798C, 0x2000BA36, 0x40020C14, 15, 0, 'F36331CF'),
    ('srdR',    'DIRRigth', 0x08007776, 0x080079A4, 0x2000BA8A, 0x40020414, 9,  1, 'F3632149'),
)
DIRECTIONS = ((0, 1, 128), (1, 255, 0), (128, 0, 255), (255, 128, 1))
SEEDS = (0x12348157, 0x54320355, 0xA578B511, 0xDEADBEAF)
LAYOUT = [84, 2, 2, 2]
PHASE_START, PHASE_END, MARKER = 0x39100000, 0x39110000, 0x600D00B8


def trace_case(source, direction, port, seed, bit, compare):
    mask = 1 << bit
    changed = (seed & ~mask) | ((direction == compare) << bit)
    return [('read', source, 1, direction), ('read', port, 4, seed), ('write', port, 4, changed)]


def capture(cpu, access, addr, width, value):
    if access == UC_MEM_READ:
        value = int.from_bytes(cpu.mem_read(addr, width), 'little')
    return ('read' if access == UC_MEM_READ else 'write', addr, width, value)


def archive_oracles():
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    lines = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in lines}
    assert rows[0x080074CE][1].startswith('LDR\t') and rows[0x080074D2][1] == 'ORR\tR1, R1, #1'
    assert rows[0x080074D6][1] == 'STR\tR1, [R2, #0]'
    traces = [[] for _ in DIRECTIONS]
    for route, (root, alias, first, literal, address, port, bit, compare, bfi) in enumerate(ROUTES):
        assert rows[first + 2][1] == 'LDRB\tR1, [R1, #0]'
        assert rows[first + 4][1] == f'CMP\tR1, #{compare}'
        assert rows[first + 20][0] == bfi
        assert rows[first + 24][1] == 'STR\tR1, [R2, #0]'
        packed = struct.pack('<II', address, port)
        assert rows[literal] == (f'{address & 0xFFFF:04X}{address >> 16:04X}', f'_{root}+2')
        assert rows[literal + 4] == (f'{port & 0xFFFF:04X}{port >> 16:04X}', f'{alias}+0')
        cpu = arm.Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
        for base, size in ((first & ~0xFFF, 0x1000), (address & ~0xFFF, 0x1000), (0x40020000, 0x2000)):
            cpu.mem_map(base, size)
        end = first + 26
        cpu.mem_write(first, machine_bytes(rows, first, end))
        cpu.mem_write(literal, packed)
        trace = []

        def observe(machine, access, addr, width, value, _):
            if addr not in (literal, literal + 4):
                trace.append(capture(machine, access, addr, width, value))

        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe)
        for index, (directions, seed) in enumerate(zip(DIRECTIONS, SEEDS)):
            direction = directions[route]
            cpu.mem_write(address - 2, bytes((0xEC, 0xAD, direction, 0xFE)))
            cpu.mem_write(port, struct.pack('<I', seed))
            cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
            trace.clear()
            cpu.emu_start(first | 1, end, count=12)
            assert trace == trace_case(address, direction, port, seed, bit, compare), trace
            assert int.from_bytes(cpu.mem_read(port, 4), 'little') == trace[-1][3]
            traces[index].extend(trace)
    return traces


def fixtures():
    input_dir = WORK / 'inputs'
    input_dir.mkdir(parents=True, exist_ok=True)
    source = input_dir / 'ShuttleDirectionsProbe.mpas'
    units = [input_dir / f'{name}.mpas' for name in ('uMainVar', 'uPerf', 'uTimers', 'uDriveFunMit', 'uTranslate')]
    raw, _ = read_source(SOURCE)
    layout = re.search(r'(?ims)^[ \t]*tspeedRampData\s*=\s*record\b.*?^[ \t]*end\s*;', raw)[0]
    layout = '\n'.join(line.split('//')[0].rstrip() for line in layout.splitlines())
    drive = DRIVE.replace(RECORD, layout)
    for path, body in zip(units, (*declarations(), TIMER, drive, CONSUMER.format(body=BODY)), strict=True):
        write_fixture(path, body)
    expected, statements = [], []

    def result(expression, value):
        statements.append(f'  Results[{len(expected)}] := {expression};')
        expected.append(value)

    result('SizeOf(srdLift)', LAYOUT[0])
    for (root, *_), offset in zip(ROUTES, LAYOUT[1:]):
        result(f'DWord(@{root}.Direction)-DWord(@{root})', offset)
        statements.extend([f'  {root}.vdiv := $EC;', f'  {root}.run_state := $AD;', f'  {root}.Drive0 := $FE;'])
    for index, directions in enumerate(DIRECTIONS):
        for (root, *_), direction in zip(ROUTES, directions):
            statements.append(f'  {root}.Direction := {direction};')
        result(f'${PHASE_START + index:08X}', PHASE_START + index)
        statements.append('  ApplyDirections();')
        result(f'${PHASE_END + index:08X}', PHASE_END + index)
        result('ScopeProbe.Count', 73)
    write_fixture(source, '\n'.join(['program ShuttleDirectionsProbe;', 'uses uMainVar, uPerf, uTimers, uDriveFunMit, uTranslate;',
                  f'var Results: array[0..{len(expected)}] of DWord;', 'begin', *statements,
                  f'  Results[{len(expected)}] := ${MARKER:08X};', '  while true do;', 'end.', '']))
    return source, units, expected


def run_arm(archive):
    source, units, expected = fixtures()
    hashes = {path.name: sha(path) for path in (source, *units)}
    profiles = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(source, units, out, profile, target=TARGET.name, dtcm_layout=PROFILE)
        symbols = (out / (source.stem + '.symbols.txt')).read_text().splitlines()

        def resolve(name):
            address, = (int(parts[0], 16) for line in symbols
                        if len(parts := line.split()) == 3 and parts[2].endswith('_$$_' + name.upper()))
            return address

        roots = [resolve(route[0]) for route in ROUTES]
        old_to_new = {route[4]: base + 2 for route, base in zip(ROUTES, roots)}
        results = resolve('Results')
        starts = {results + 4 * (len(LAYOUT) + 3*i): PHASE_START + i for i in range(len(DIRECTIONS))}
        ends = {address + 4: marker - PHASE_START + PHASE_END for address, marker in starts.items()}
        cases = []
        factory = arm.Uc

        def watch(*args):
            cpu = factory(*args)
            active = False

            def observe(machine, access, addr, width, value, _):
                nonlocal active
                if access != UC_MEM_READ and width == 4:
                    if starts.get(addr) == value:
                        for route in ROUTES:
                            machine.mem_write(route[5], struct.pack('<I', SEEDS[len(cases)]))
                        active = True
                        cases.append([])
                    if ends.get(addr) == value:
                        active = False
                if active and (any(root <= addr < root + LAYOUT[0] for root in roots)
                               or 0x40000000 <= addr < 0x60000000 or 0xE0000000 <= addr < 0xF0000000):
                    cases[-1].append(capture(machine, access, addr, width, value))

            emulate = cpu.emu_start

            def start(*args, **kwargs):
                cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe)
                return emulate(*args, **kwargs)

            cpu.emu_start = start
            return cpu

        with patch.object(arm, 'Uc', watch):
            values, _ = arm.execute_target(out, source.stem, len(expected), MARKER, TARGET, inspect_dtcm=True)
        assert values == expected, (profile, values)
        mapped = [[(access, old_to_new.get(address, address), width, value)
                   for access, address, width, value in case] for case in archive]
        assert cases == mapped, (profile, cases, mapped)
        profiles[profile] = {'values': values, 'trace': cases, 'binSha256': result['sha256'],
                             'disasmSha256': sha(out / (source.stem + '.disasm.txt'))}
    assert hashes == {path.name: sha(path) for path in (source, *units)}
    return profiles, hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only', action='store_true')
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    archive = archive_oracles()
    report = {'archiveListingSha256': LISTING_SHA, 'archive': archive, 'hardwareTested': False}
    if not args.archive_only:
        report['profiles'], report['fixtureSha256'] = run_arm(archive)
        report['projectDiagnostic'] = import_project(minimum_line=825)
    assert snapshot == verify_snapshot(PROJECT) and sha(LISTING) == LISTING_SHA
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / ('archive.json' if args.archive_only else 'results.json')).write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'Archived direction writes: {sum(map(len, archive))} operations')
    if not args.archive_only:
        print(report['projectDiagnostic'])


if __name__ == '__main__':
    main()
