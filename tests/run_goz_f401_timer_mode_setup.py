"""Verify shared timer mode setup, including ordered MMIO and DShot data."""

import argparse
import json
import re
import struct
from unittest.mock import patch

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
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP


ROOT, TARGET = tim3.ROOT, tim3.TARGET
WORK = ROOT / 'build/parallel-f401-size/timer-mode-setup'
BASE = commands.WORK
FIX = 'goz-share-timer-mode-setup'
NAMES = ['PSC', 'ARR', 'CCR1', 'CCR2', 'CCR3', 'CCR4']
TIMER_DATA = dict(zip((0x40000428, 0x4000042C, *tim3.COMPARES), NAMES))
MODES = (*tim3.MODES, 0x00320108, 0x0032010A, 0xFFFF0109, 0x101, 0x105)


def trace(cpu, stop, entry, words, *, init=None, buffers=(), barriers=()):
    events = []
    steps = 0
    stack = cpu.reg_read(UC_ARM_REG_SP)
    ram = dict(zip(words, ('VarCW0', 'VarCW1')))

    def word(address, value):
        cpu.mem_write(address, struct.pack('<I', value))

    def read(address, width):
        return int.from_bytes(cpu.mem_read(address, width), 'little')

    def observe(uc, access, address, width, value, _):
        if 0x42000000 <= address < 0x44000000:
            assert width == 4
            offset = address - 0x42000000
            register = 0x40000000 + (offset//32 & ~3)
            bit = (offset//4) % 32
            if access == UC_MEM_READ:
                word(address, (read(register, 4) >> bit) & 1)
            else:
                word(register, (read(register, 4) & ~(1 << bit)) | ((value & 1) << bit))
        if access == UC_MEM_READ:
            value = read(address, width)
        value = buffers.get(value, value) if isinstance(buffers, dict) else value
        events.append(('read' if access == UC_MEM_READ else 'write',
                       ram.get(address, TIMER_DATA.get(address, address)), width, value))

    def instruction(uc, pc, width, _):
        nonlocal steps
        steps += 1
        if pc in barriers:
            assert width == 4 and bytes(uc.mem_read(pc, width)) == b'\xbf\xf3\x4f\x8f'
            events.append(('dsb',))

    sources = UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE
    cpu.hook_add(sources, observe, begin=0x40000000, end=0x43FFFFFF)
    cpu.hook_add(sources, observe, begin=0xE000E100, end=0xE000E17F)
    for address in words:
        cpu.hook_add(UC_HOOK_MEM_WRITE, observe, begin=address, end=address+1)
    cpu.hook_add(UC_HOOK_CODE, instruction)

    def call(pc):
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(pc | 1, stop, count=20000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == stack

    if init is not None:
        call(init)
    results = {}
    for mode in MODES:
        events.clear()
        steps = 0
        cpu.reg_write(UC_ARM_REG_R0, mode)
        call(entry)
        parameters = [event for event in events
                      if event[0] == 'write' and event[1] in {*TIMER_DATA.values(), *ram.values()}]
        results[f'{mode:08X}'] = {'registerAndDShotValues': parameters, 'events': events.copy(),
                                  'instructionCount': steps}
    return results


def native_trace(oracle):
    cpu, stop, _, _ = hx711.real32.build_native_model(oracle)
    row = oracle['artifacts']['lst']
    listing = (ROOT / row['path']).read_text(encoding='cp1251')
    entry = int(re.search(r'^_SetRegTimer:\n(?:;[^\n]*\n)*0x(\w+)', listing, re.M)[1], 16)
    words = [int(re.search(rf'^0x(200\w+)\s+\[2\]\s+uTim3DMA401_VarCW{i}\s*$', listing, re.M)[1], 16)
             for i in range(2)]
    return trace(cpu, stop, entry, words)


def arm_trace(image):
    symbols = tim3.full.symbols_at(image.with_suffix('.symbols.txt'))
    stop = symbols['PASCALMAIN']
    cpu, _ = tim3.full.adxl.prepare_image(image.read_bytes(), TARGET, flash_base=TARGET.flash_base, stop_before=stop)
    words = [symbols[tim3.VAR_PREFIX+f'VARCW{i}'] for i in range(2)]
    buffers = {symbols[tim3.VAR_PREFIX+f'ARTIM3CH{i}']: f'CH{i}' for i in range(1, 5)}
    barriers = {address for name, address in symbols.items()
                if name.endswith(('_$$_COMPLETECLOCKENABLE', '_$$_COMPLETEDMA1START'))}
    return trace(cpu, stop, symbols[mode_reply.TIMER], words,
                 init=symbols[clear.CLEAR], buffers=buffers, barriers=barriers)


def statistics(image):
    report = json.loads((image.parent / 'build-statistics.json').read_bytes())
    indexed = {routine['address']: routine['name'] for routine in report['functions']}
    entry = next(routine for routine in report['functions'] if routine['name'] == mode_reply.TIMER)
    calls = [indexed.get(call['target'], '') for call in entry['calls']]
    return {'flashBytes': report['memory']['flashUsed'], 'instructionBytes': entry['instructionBytes'],
            'dmaStartSites': sum('APCSTARTTIMER3DMA1' in name for name in calls)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-only', action='store_true')
    args = parser.parse_args()
    oracle = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    inputs = ROOT / oracle['runPath'] / 'inputs'
    for name, digest in oracle['sourceHashes'].items():
        assert sha(inputs / name) == digest
    source = inputs / 'uTim3DMA401.mpas'
    original = source.read_bytes().decode('cp1251')
    (prepared,), late, applied = prepare_fixed_sources([source], [original], [pwm.FIX, clear.FIX, FIX])
    assert not late and [item['id'] for item in applied] == [pwm.FIX, clear.FIX, FIX]
    assert list(map(len, original.splitlines(keepends=True))) == list(map(len, prepared.splitlines(keepends=True)))
    assert all(item['sha256'] == GOZ_TIM3_PWM_SHA256 for item in applied)

    reference = native_trace(oracle['runs'][0])
    previous = json.loads((ROOT / 'reports/goz-f401-command-bytes.json').read_bytes())
    baseline = {}
    for row in previous['profiles']:
        profile = row['profile']
        image = BASE / profile / 'MyProject.bin'
        assert sha(image) == row['imageSha256']
        actual = arm_trace(image)
        for key in reference:
            assert actual[key]['registerAndDShotValues'] == reference[key]['registerAndDShotValues'], (
                key, actual[key]['registerAndDShotValues'], reference[key]['registerAndDShotValues'])
        baseline[profile] = dict(row, statistics=statistics(image), modeTrace=actual)
        print(profile, baseline[profile]['statistics'],
              {mode: actual[mode]['instructionCount'] for mode in ('00320109', '00000102', 'FFFFFFFF')}, flush=True)
    if args.baseline_only:
        print('native:', {mode: reference[mode]['instructionCount']
                          for mode in ('00320109', '00000102', 'FFFFFFFF')})
        return
    fixes = [pwm.FIX, clear.FIX, packing.FIX, mode_reply.FIX, greeting.FIX, commands.FIX, FIX]
    with patch.object(tim3, 'WORK', WORK):
        profiles = tim3.compare_images(tim3.BASELINE, inputs / 'F401.mppar', extra_fixes=fixes)
    for result in profiles:
        profile = result['profile']
        before = BASE / profile / 'MyProject.bin'
        after = WORK / profile / 'MyProject.bin'
        old = baseline[profile]
        measured = arm_trace(after)
        for key in reference:
            assert measured[key]['events'] == old['modeTrace'][key]['events'], key
        stats = statistics(after)
        assert stats['flashBytes'] < old['statistics']['flashBytes']
        assert old['statistics']['dmaStartSites'] == 3 and stats['dmaStartSites'] == 1
        assert result['traceSha256'] == old['traceSha256'] and result['staticRamBytes'] == old['staticRamBytes']
        assert dma2.arm_trace(after) == dma2.arm_trace(before)
        assert greeting.trace(greeting.arm(after)) == greeting.trace(greeting.arm(before))
        assert clear.arm(after) == clear.arm(before)
        assert commands.trace(commands.arm_model(after)) == commands.trace(commands.arm_model(before))
        assert packing.trace_packets(after) == packing.trace_packets(before)
        assert hx711.capture(hx711.make_arm_sender(after), hx711.samples()) == hx711.capture(hx711.make_arm_sender(before), hx711.samples())
        scenario = edges.SCENARIOS['simultaneous_with_serial']
        assert edges.run_burst(edges.arm_model(after), scenario) == edges.run_burst(edges.arm_model(before), scenario)
        result.pop('beforeFlashBytes')
        result.update(previousStatistics=old['statistics'], statistics=stats,
                      previousInstructions={key: trace['instructionCount'] for key, trace in old['modeTrace'].items()},
                      modeTrace=measured)
        print(profile, stats,
              {mode: measured[mode]['instructionCount'] for mode in ('00320109', '00000102', 'FFFFFFFF')}, flush=True)
    report = {'status': 'passed', 'hardwareAccessed': False, 'fix': FIX,
              'sourceSha256': GOZ_TIM3_PWM_SHA256, 'profiles': profiles,
              'native': {key: {'registerAndDShotValues': row['registerAndDShotValues'],
                               'instructionCount': row['instructionCount']} for key, row in reference.items()}}
    (ROOT / 'reports/goz-f401-timer-mode-setup.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
