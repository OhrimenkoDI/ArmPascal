"""Audit Shuttle JOG flag stores and surrounding mPARM predicates."""

import argparse
from itertools import product
import json
from pathlib import Path
import re
import struct
from unittest.mock import patch

import apc
import run_goz_shuttle_outprog as arm_trace
from run_goz_shuttle_dtcm_profile import import_project, write_fixture
from test_goz_shuttle_dtcm import declarations
from test_goz_shuttle_jog_flag import source_for

from arm_emulator import Uc
from audit_aero15t_dtcm_startup import machine_bytes
from audit_shuttle_mainvar import LISTING, LISTING_SHA, PROJECT, TARGET
from compat.corpus import sha, verify_snapshot
from compat.frontend import tokenize
from compat.goz_shuttle_dtcm import PROFILE
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8,
                              UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7)


WORK = Path(__file__).resolve().parents[1] / 'build/f767-shuttle-jog-flag'
MAIN_STATUS, INP_PROG, OUT_PROG, INP_UART = 0x2000F000, 0x2000F008, 0x2000F018, 0x2000F028
JOG_POS, JOG_STATE = 0x2000E9AC, 0x2000E9B9
AKB_ENERGY, AKB_VOLTAGE = 0x2000F156, 0x2000F148
JOG_MASK = 1 << 17
MARKER = 0x600D00B5


def archive_word(rows, address):
    opcode, _ = rows[address]
    data = bytes.fromhex(opcode)
    assert len(data) == 4
    return data[:2][::-1] + data[2:][::-1]


def execute(rows, segments, literals, stops, initial=(), registers=(), *, fpu=False):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    base = 0x08000000
    end = base + 0x20000
    cpu.mem_map(base, end - base)
    cpu.mem_map(0x20000000, 0x20000)
    for first, last in segments:
        cpu.mem_write(first, machine_bytes(rows, first, last))
    for address in literals:
        cpu.mem_write(address, archive_word(rows, address))
    for address, width, value in initial:
        cpu.mem_write(address, value.to_bytes(width, 'little'))
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    for register, value in registers:
        cpu.reg_write(register, value)
    if fpu:
        cpu.mem_map(0xE000E000, 0x1000)
        # Enable CP10 and CP11 with the archived startup's original instructions.
        first, last = 0x08019CFA, 0x08019D0A
        cpu.mem_write(first, machine_bytes(rows, first, last))
        cpu.emu_start(first | 1, last, count=10)
    reached, trace = [], []

    def instruction(machine, address, _width, _user):
        if address in stops:
            reached.append(address)
            machine.emu_stop()

    def memory(machine, access, address, width, value, _):
        if base <= address < end:
            assert access == UC_MEM_READ and address in literals, hex(address)
            return
        if access == UC_MEM_READ:
            value = int.from_bytes(machine.mem_read(address, width), 'little')
        trace.append(('read' if access == UC_MEM_READ else 'write', address, width, value))

    cpu.hook_add(UC_HOOK_CODE, instruction)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory)
    cpu.emu_start(segments[0][0] | 1, 0, count=128)
    target, = reached
    return target, trace


def translate_paths(rows):
    source = (PROJECT / 'uTranslate.mpas').read_bytes().decode('cp1251')
    active = [token.line for token in tokenize(source) if token.kind == 'id' and token.text.lower() == 'sjogliftbit']
    assert active == [521, 585, 588], active
    guards = []
    comparisons = [(526, 2, 0x08006988, 0x0800698E, 0x08006A7C), (549, 5, 0x08006A84, 0x08006A88, 0x08006A92),
                   (557, 6, 0x08006A9A, 0x08006A9E, 0x08006AA8), (565, 7, 0x08006AB0, 0x08006AB4, 0x08006ABE),
                   (573, 8, 0x08006AC6, 0x08006ACA, 0x08006AD4), (581, 0, 0x08006ADC, 0x08006ADE, 0x08006AF2)]
    for line, comparison, first, yes, no in comparisons:
        for jog, equal in product(range(2), repeat=2):
            value = comparison + 1 - equal
            target, trace = execute(rows, [(first, yes)], (), (yes, no),
                                    [(MAIN_STATUS, 4, jog * JOG_MASK)], [(UC_ARM_REG_R0, value)])
            assert target == (yes if equal else no) and not trace, (line, jog, value, target, trace)
            guards.append({'line': line, 'jog': jog, 'value': value, 'target': hex(target)})
    stores = []
    for line, first, end, bit, state in ((521, 0x0800696C, 0x0800697C, 1, 10),
                                        (585, 0x08006ADE, 0x08006AEE, 1, 100),
                                        (588, 0x08006AF2, 0x08006B08, 0, 0)):
        for seed in (0xAA5500FF & ~JOG_MASK, 0xAA5500FF | JOG_MASK):
            target, trace = execute(rows, [(first, end)], (0x08006C2C, 0x08006C30, 0x08006C54), (end,),
                                    [(MAIN_STATUS, 4, seed), (JOG_POS, 1, 0xA5), (JOG_STATE, 1, 0xA5)])
            expected = [('read', MAIN_STATUS, 4, seed), ('write', MAIN_STATUS, 4, (seed & ~JOG_MASK) | (bit << 17)),
                        ('write', JOG_STATE, 1, state)]
            if bit == 0:
                expected.append(('write', JOG_POS, 1, 0))
            assert trace == expected, (line, trace, expected)
            stores.append({'line': line, 'seed': seed, 'target': hex(target), 'trace': trace})
    return guards, stores


def battery_condition(rows):
    results = []
    literals = (0x0800EA20, 0x0800EA24, 0x0800EA14, 0x0800EA28, 0x0800EA18, 0x0800EA1C, 0x0800EA10)
    for jog, floor, out_on, offline, energy, voltage in product(range(2), range(2), range(2), range(2),
                                                                (19, 20, 24, 25, 65535), (274, 275)):
        status = 0xA5200007 | (jog << 17) | (offline << 15)
        inputs = 0xA5120007 | (floor << 11)
        out = 0x5A430009 | (out_on << 15)
        real_bits, = struct.unpack('<I', struct.pack('<f', voltage))
        target, trace = execute(rows, [(0x0800E75A, 0x0800E802)], literals, (0x0800E802, 0x0800E80C),
            [(MAIN_STATUS, 4, status), (INP_PROG, 4, inputs), (OUT_PROG, 4, out),
             (AKB_ENERGY, 2, energy), (AKB_VOLTAGE, 4, real_bits)], fpu=True)
        condition = (not jog and floor and ((energy < 25 and not out_on) or energy < 20 or voltage < 275 or offline))
        assert target == (0x0800E802 if condition else 0x0800E80C)
        assert trace == [('read', MAIN_STATUS, 4, status), ('read', INP_PROG, 4, inputs),
            ('read', AKB_ENERGY, 2, energy), ('read', OUT_PROG, 4, out), ('read', AKB_ENERGY, 2, energy),
            ('read', AKB_VOLTAGE, 4, real_bits), ('read', MAIN_STATUS, 4, status)], trace
        results.append({'inputs': [jog, floor, out_on, offline, energy, voltage], 'target': hex(target), 'trace': trace})
    return results


def safety_condition(rows):
    results = []
    literals = (0x0800EA20, 0x0800EA74, 0x0800EA78, 0x0800EA7C, 0x0800EA80, 0x0800ED90)
    positions = dict(zip((UC_ARM_REG_R4, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10),
                         (0x0800EA5C, 0x0800EA54, 0x0800EA4C, 0x0800EA44, 0x0800EA3C, 0x0800EA38), strict=True))
    registers = [(register, int.from_bytes(archive_word(rows, address), 'little'))
                 for register, address in positions.items()]
    assert all(value == MAIN_STATUS for _, value in registers)
    nonjog_status = (0, 1, 2, 4, 8, 16, 31)
    for jog, lift, servo, door, remote, alarms in product(range(2), range(2), range(2), range(2),
                                                           nonjog_status, range(4)):
        status = 0x80000007 | (jog << 17) | (lift << 13) | (remote << 8) | ((jog ^ door) << 25)
        uart = 0x5A130008 | (servo << 23) | ((alarms & 1) << 7) | ((alarms >> 1) << 15)
        inputs = 0xA5120007 | (door << 23)
        expected = (jog and (lift or servo)) or (not jog and (remote or alarms or not door))
        value = (status & ~(1 << 25)) | (int(bool(expected)) << 25)
        target, trace = execute(rows, [(0x0800E942, 0x0800EA04), (0x0800EA84, 0x0800EA8E)], literals,
            (0x0800EA8E,), [(MAIN_STATUS, 4, status), (INP_UART, 4, uart), (INP_PROG, 4, inputs)], registers)
        assert trace == [('read', MAIN_STATUS, 4, status), ('read', INP_UART, 4, uart)] + [
            ('read', MAIN_STATUS, 4, status)] * 7 + [('read', INP_UART, 4, uart)] * 2 + [
            ('read', INP_PROG, 4, inputs), ('read', MAIN_STATUS, 4, status), ('write', MAIN_STATUS, 4, value)], trace
        results.append({'inputs': [jog, lift, servo, door, remote, alarms], 'target': hex(target), 'trace': trace})
    return results


def fixture(archived_stores):
    input_dir = WORK / 'inputs'
    input_dir.mkdir(parents=True, exist_ok=True)
    source = input_dir / 'ShuttleJogFlagProbe.mpas'
    paths = [input_dir / f'{name}.mpas' for name in ('uMainVar', 'uPerf', 'uTranslate')]
    owner, aliases = declarations()
    aliases = aliases.replace('implementation', '    sJOGLIFTBit:sbit at MainStatus.17;\nimplementation')
    for path, body in zip(paths, (owner, aliases, source_for()), strict=True):
        write_fixture(path, body)
    expected, statements = [], []
    starts, ends = {}, {}

    def result(expression, value):
        statements.append(f'  Results[{len(expected)}] := {expression};')
        expected.append(value)

    for index, (case, request) in enumerate(zip(archived_stores, (1, 1, 0, 0, 2, 2), strict=True)):
        statements.extend([f'  MainVar.MainStatus := ${case["seed"]:08X};',
                           '  JOGposition.StateOk := $A5;', '  JOGposition.TOM := $A5;'])
        begin, end = arm_trace.PHASE_START + index, arm_trace.PHASE_END + index
        starts[len(expected)*4] = begin
        result(f'${begin:08X}', begin)
        statements.append(f'  ApplyJOG({request});')
        ends[len(expected)*4] = end
        result(f'${end:08X}', end)
        result('MainVar.MainStatus', case['trace'][1][3])
        result('JOGposition.StateOk', case['trace'][2][3])
        result('JOGposition.TOM', 0xA5 if request in (0, 1) else 0)
        result('JOGposition.SelPosDir', 0 if request in (0, 1) else 73)
    write_fixture(source, '\n'.join(['program ShuttleJogFlagProbe;', 'uses uMainVar, uPerf, uTranslate;',
                  f'var Results: array[0..{len(expected)}] of DWord;', 'begin', *statements,
                  f'  Results[{len(expected)}] := ${MARKER:08X};', '  while true do;', 'end.', '']))
    return source, paths, expected, starts, ends


def run_arm(archive_stores):
    source, units, expected, starts, ends = fixture(archive_stores)
    hashes = {path.name: sha(path) for path in (source, *units)}
    profiles = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(source, units, out, profile, target=TARGET.name, dtcm_layout=PROFILE)
        symbols = (out / (source.stem + '.symbols.txt')).read_text().splitlines()
        position, = (int(parts[0], 16) for line in symbols
                     if len(parts := line.split()) == 3 and parts[2].endswith('_$$_JOGPOSITION'))
        byte_addresses = {position: JOG_POS, position + 13: JOG_STATE}
        watch_memory = arm_trace.memory_event

        def observe(cpu, access, addr, width, value):
            if addr in byte_addresses:
                assert access != UC_MEM_READ and width == 1, (access, addr, width, value)
                return ('write', byte_addresses[addr], width, value)
            return watch_memory(cpu, access, addr, width, value)

        with (patch.object(arm_trace, 'ADDRESS', MAIN_STATUS), patch.object(arm_trace, 'MARKER', MARKER),
              patch.object(arm_trace, 'memory_event', observe)):
            trace = arm_trace.execute(out, source, expected, starts, ends)
        assert trace == [case['trace'] for case in archive_stores], (profile, trace)
        profiles[profile] = {'binSha256': result['sha256'], 'trace': trace, 'values': expected,
            'jogRecordAddress': hex(position), 'disasmSha256': sha(out / (source.stem + '.disasm.txt'))}
    assert {path.name: sha(path) for path in (source, *units)} == hashes
    return {'sourceSha256': hashes, 'profiles': profiles, 'projectDiagnostic': import_project(minimum_line=650)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only', action='store_true')
    args = parser.parse_args()
    snapshot = verify_snapshot(PROJECT)
    assert sha(LISTING) == LISTING_SHA
    source = LISTING.read_text(encoding='cp1251')
    lines = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', source, re.M)
    rows = {int(address, 16): (opcode, operand) for address, opcode, operand in lines}
    guards, stores = translate_paths(rows)
    battery = battery_condition(rows)
    safety = safety_condition(rows)
    assert sha(LISTING) == LISTING_SHA and verify_snapshot(PROJECT) == snapshot
    WORK.mkdir(parents=True, exist_ok=True)
    result = {'listingSha256': LISTING_SHA, 'hardwareTested': False, 'translateComparisons': guards,
              'translateStores': stores, 'batteryCondition': battery, 'safetyCondition': safety}
    if not args.archive_only:
        result.update(run_arm(stores))
    filename = 'archive-results.json' if args.archive_only else 'results.json'
    (WORK / filename).write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(len(guards), len(stores), len(battery), len(safety), 'archived cases matched')


if __name__ == '__main__':
    main()
