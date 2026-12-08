"""Exercise all legal TIM3 compare values and nearby rejected values on ARM."""

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compat.fixes import GOZ_TIM3_PWM_SHA256, prepare_fixed_sources
import audit_goz_f401_hx711_edges as edges
import run_goz_f401_command_bytes as commands
import run_goz_f401_dma2_packing as dma2
import run_goz_f401_greeting as greeting
import run_goz_f401_hx711_append as hx711
import run_goz_f401_mode_reply as mode_reply
import run_goz_f401_pack_telemetry as packing
import run_goz_f401_pwm_cases as pwm
import run_goz_f401_tim3 as tim3
import run_goz_f401_tim3_clear as clear
import run_goz_f401_timer_mode_setup as modes
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_SP)


ROOT, TARGET = tim3.ROOT, tim3.TARGET
BASE = modes.WORK
WORK = ROOT / 'build/parallel-f401-size/pwm-scales'
FIX = 'goz-share-pwm-scales'
ENTRY = tim3.PREFIX+'SETPWMTIMER$WORD$WORD$WORD$WORD'
REGS = UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
SETTINGS = dict.fromkeys(tim3.MODES[:6], (2000, 3, 1))
SETTINGS.update({0x108: (300, 7, 1), 0x106: (2000, 441, 125), 0x107: (2000, 21, 2)})
DSHOT = tim3.MODES[6:9]
ROUNDING = {'nearest': 0, 'up': 0x00400000, 'down': 0x00800000, 'zero': 0x00C00000}
REPRESENTATIVE = (tim3.MODES[0], 0x108, 0x106, 0x107)
TIMING_VECTOR = (1, 300, 2000, 65535)


def vectors(mode):
    count = SETTINGS[mode][0]
    values = range(count+1) if mode in REPRESENTATIVE else (0, 1, count-1, count)
    for value in values:
        yield value, value, value, value
    yield TIMING_VECTOR
    yield count+1, 0x7FFF, 0x8000, 0xFFFF
    yield 0xFFFF, count, 0x8000, count+1


def native(oracle):
    cpu, stop, _, _ = hx711.real32.build_native_model(oracle)
    row = oracle['artifacts']['lst']
    listing = (ROOT / row['path']).read_text(encoding='cp1251')
    entry = int(re.search(r'^_SetPWMTimer:\n(?:;[^\n]*\n)*0x(\w+)', listing, re.M)[1], 16)

    def ram(name):
        return int(re.search(rf'^0x(200\w+)\s+\[\d+\]\s+{name}\s*$', listing, re.M | re.I)[1], 16)

    return cpu, stop, entry, ram('_RegRab'), [ram(f'uTim3DMA401_gvarW{i}') for i in range(1, 5)]


def arm(image):
    symbols = tim3.full.symbols_at(image.with_suffix('.symbols.txt'))
    cpu, stop, _, _ = hx711.real32.build_arm_model(image.read_bytes(), symbols)
    return (cpu, stop, symbols[ENTRY], symbols[tim3.VAR_PREFIX+'REGRAB'],
            [symbols[tim3.VAR_PREFIX+f'GVARW{i}'] for i in range(1, 5)])


def trace(model, *, native_startup=False):
    cpu, stop, entry, mode_address, dshot = model
    stack = cpu.reg_read(UC_ARM_REG_SP)
    compare_writes = []
    steps = 0

    def observe(uc, _kind, address, width, value, _):
        assert address in tim3.COMPARES and width == 4, (hex(address), width)
        compare_writes.append((address, value))

    def instruction(uc, pc, width, _):
        nonlocal steps
        steps += 1

    def call(mode, values):
        cpu.mem_write(mode_address, struct.pack('<I', mode))
        for register, value in zip(REGS, values, strict=True):
            cpu.reg_write(register, value)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        compare_writes.clear()
        cpu.emu_start(entry | 1, stop, count=2000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == stack

    cpu.hook_add(UC_HOOK_MEM_WRITE, observe, begin=0x40000400, end=0x40000443)
    fpscr = 0x30000000
    cpu.mem_map(fpscr, 0x1000)
    cpu.mem_write(fpscr, bytes.fromhex('e1ee100a7047'))  # vmsr FPSCR,r0; bx lr
    startup_rounding = cpu.reg_read(UC_ARM_REG_FPSCR) & 0x00C00000

    def select_rounding(setting):
        cpu.reg_write(UC_ARM_REG_R0, setting)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(fpscr | 1, stop, count=3)
        assert cpu.reg_read(UC_ARM_REG_FPSCR) & 0x00C00000 == setting

    matched = 0
    hashes = {}
    if native_startup:
        assert startup_rounding == ROUNDING['zero']
    rounding = {'zero': startup_rounding} if native_startup else ROUNDING
    for name, setting in rounding.items():
        select_rounding(setting)
        digest = hashlib.sha256()
        for mode, (limit, factor, denominator) in SETTINGS.items():
            for values in vectors(mode):
                call(mode, values)
                expected = [value*factor//denominator if value <= limit else 0 for value in values]
                assert compare_writes == list(zip(tim3.COMPARES, expected)), (
                    hex(mode), hex(setting), values, compare_writes, expected)
                digest.update(struct.pack('<4H', *(value for _, value in compare_writes)))
                matched += len(values)
        hashes[name] = digest.hexdigest()

    for mode in DSHOT:
        for values in (TIMING_VECTOR, (65535, 32768, 0, 1)):
            call(mode, values)
            assert not compare_writes
            assert tuple(int.from_bytes(cpu.mem_read(address, 2), 'little') for address in dshot) == values
    for mode in (0x00320108, 0x0032010A, 0x1FF, 0, 0xFFFFFFFF):
        call(mode, TIMING_VECTOR)
        assert not compare_writes
        assert tuple(int.from_bytes(cpu.mem_read(address, 2), 'little') for address in dshot) == (65535, 32768, 0, 1)

    counters = {}
    cpu.hook_add(UC_HOOK_CODE, instruction)
    for mode in (*REPRESENTATIVE, 0x102, 0xFFFFFFFF):
        steps = 0
        call(mode, TIMING_VECTOR)
        counters[f'{mode:08X}'] = steps
    result = {'matchedValues': matched, 'compareSha256': hashes, 'instructionCounts': counters}
    if native_startup:
        select_rounding(ROUNDING['nearest'])
        call(0x106, (1, 1, 1, 1))
        assert compare_writes == list(zip(tim3.COMPARES, [4]*4))
        result['nearestOverrideOneShot42AtOne'] = 4
    return result


def statistics(image):
    report = json.loads((image.parent / 'build-statistics.json').read_bytes())
    indexed = {routine['address']: routine['name'] for routine in report['functions']}
    entry = next(routine for routine in report['functions'] if routine['name'] == ENTRY)
    calls = [indexed.get(call['target'], '') for call in entry['calls']]
    return {'flashBytes': report['memory']['flashUsed'], 'instructionBytes': entry['instructionBytes'],
            'scaledCountSites': sum('APCTIM3SCALEDCOUNT' in name for name in calls),
            'counterValueSites': sum('APCTIM3COUNTERVALUE' in name for name in calls),
            'scaledCountLinked': any('APCTIM3SCALEDCOUNT' in name for name in indexed.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-only', action='store_true')
    parser.add_argument('--output', type=Path, default=WORK)
    parser.add_argument('--report', type=Path, default=ROOT/'reports/goz-f401-pwm-scales.json')
    args = parser.parse_args()
    output = args.output.resolve()
    oracle = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    inputs = ROOT / oracle['runPath'] / 'inputs'
    for name, digest in oracle['sourceHashes'].items():
        assert sha(inputs / name) == digest
    source = inputs / 'uTim3DMA401.mpas'
    original = source.read_bytes().decode('cp1251')
    (prepared,), late, applied = prepare_fixed_sources([source], [original], [pwm.FIX, clear.FIX, modes.FIX, FIX])
    assert not late and [item['id'] for item in applied] == [clear.FIX, modes.FIX, FIX]
    assert list(map(len, original.splitlines(keepends=True))) == list(map(len, prepared.splitlines(keepends=True)))
    assert all(item['sha256'] == GOZ_TIM3_PWM_SHA256 for item in applied)

    for numerator, denominator, bits in ((441,125,0x4061CAC1), (21,2,0x41280000)):
        actual = Fraction(struct.unpack('<f', struct.pack('<I', bits))[0])
        assert all(int(value*actual) == value*numerator//denominator for value in range(2001))
    fixed_point = ((2000, 3, 1, 3, 0), (300, 7, 1, 7, 0),
                   (2000, 441, 125, 924845, 18), (2000, 21, 2, 21, 1))
    for limit, numerator, denominator, multiplier, shift in fixed_point:
        assert limit*multiplier <= 0xFFFFFFFF
        assert all((value*multiplier) >> shift == value*numerator//denominator
                   for value in range(limit+1))
    reference = trace(native(oracle['runs'][0]), native_startup=True)
    previous = json.loads((ROOT / 'reports/goz-f401-timer-mode-setup.json').read_bytes())
    baseline = {}
    for row in previous['profiles']:
        profile = row['profile']
        image = BASE / profile / 'MyProject.bin'
        assert sha(image) == row['imageSha256']
        actual = trace(arm(image))
        assert set(actual['compareSha256'].values()) == {reference['compareSha256']['zero']}
        baseline[profile] = dict(row, statistics=statistics(image), pwmTrace=actual)
        print(profile, baseline[profile]['statistics'], actual['instructionCounts'], flush=True)
    if args.baseline_only:
        print('native:', reference, flush=True)
        return
    fixes = [pwm.FIX, clear.FIX, modes.FIX, FIX, packing.FIX, mode_reply.FIX, greeting.FIX, commands.FIX]
    with patch.object(tim3, 'WORK', output):
        profiles = tim3.compare_images(tim3.BASELINE, inputs / 'F401.mppar', extra_fixes=fixes)
    for result in profiles:
        profile = result['profile']
        before = BASE / profile / 'MyProject.bin'
        after = output / profile / 'MyProject.bin'
        old = baseline[profile]
        measured = trace(arm(after))
        stats = statistics(after)
        assert set(measured['compareSha256'].values()) == {reference['compareSha256']['zero']}
        assert stats['flashBytes'] < old['statistics']['flashBytes']
        assert old['statistics']['scaledCountSites'] == 8 and stats['scaledCountSites'] == 0
        assert not stats['scaledCountLinked']
        assert stats['counterValueSites'] == 0
        listing = after.with_suffix('.disasm.txt').read_text(encoding='ascii')
        routine = listing.split(f'<{ENTRY}>:\n', 1)[1].split('\n\n', 1)[0]
        assert not re.search(r'\b(?:u|s)div\w*\b', routine)
        assert len(re.findall(r'\blsr\w*\b', routine)) == 4
        assert result['traceSha256'] == old['traceSha256']
        assert result['staticRamBytes'] <= old['staticRamBytes']
        previous_modes, observed_modes = modes.arm_trace(before), modes.arm_trace(after)
        assert observed_modes.keys() == previous_modes.keys()
        for mode, observed in observed_modes.items():
            expected = previous_modes[mode]
            assert observed['events'] == expected['events'], (profile, mode)
            assert observed['registerAndDShotValues'] == expected['registerAndDShotValues'], (profile, mode)
        result['previousModeInstructionCounts'] = {
            mode: trace['instructionCount'] for mode, trace in previous_modes.items()
        }
        result['modeInstructionCounts'] = {
            mode: trace['instructionCount'] for mode, trace in observed_modes.items()
        }
        previous_dma2, observed_dma2 = dma2.arm_trace(before), dma2.arm_trace(after)
        for key in ('events', 'configBitWrites'):
            assert observed_dma2[key] == previous_dma2[key], (profile, key)
        result['dma2InitInstructions'] = observed_dma2['instructions']
        result['previousDma2InitInstructions'] = previous_dma2['instructions']
        assert greeting.trace(greeting.arm(after)) == greeting.trace(greeting.arm(before))
        assert clear.arm(after) == clear.arm(before)
        assert commands.trace(commands.arm_model(after)) == commands.trace(commands.arm_model(before))
        assert packing.trace_packets(after) == packing.trace_packets(before)
        assert hx711.capture(hx711.make_arm_sender(after), hx711.samples()) == hx711.capture(hx711.make_arm_sender(before), hx711.samples())
        scenario = edges.SCENARIOS['simultaneous_with_serial']
        assert edges.run_burst(edges.arm_model(after), scenario) == edges.run_burst(edges.arm_model(before), scenario)
        result.pop('beforeFlashBytes')
        result.update(previousStatistics=old['statistics'], statistics=stats,
                      previousPwmTrace=old['pwmTrace'], pwmTrace=measured)
        print(profile, stats, measured['instructionCounts'], flush=True)
    report = {'status': 'passed', 'hardwareAccessed': False, 'fix': FIX, 'sourceSha256': GOZ_TIM3_PWM_SHA256,
              'roundingModes': ROUNDING, 'fixedPointScales': [
                  {'limit': limit, 'numerator': numerator, 'denominator': denominator,
                   'multiplier': multiplier, 'shift': shift}
                  for limit, numerator, denominator, multiplier, shift in fixed_point],
              'profiles': profiles, 'native': reference,
              'fpcSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')}
    args.report.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
