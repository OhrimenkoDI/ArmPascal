"""Verify shared TIM3 DMA-buffer clearing against mPARM and old ARM images."""

import argparse
import hashlib
import json
import re
from unittest.mock import patch

from compat.fixes import GOZ_TIM3_PWM_SHA256, prepare_fixed_sources
import audit_goz_f401_hx711_edges as edges
import run_goz_f401_dma2_packing as dma2
import run_goz_f401_greeting as greeting
import run_goz_f401_hx711_append as hx711
import run_goz_f401_mode_reply as mode_reply
import run_goz_f401_pack_telemetry as packing
import run_goz_f401_pwm_cases as pwm
import run_goz_f401_tim3 as tim3
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_LR


ROOT = tim3.ROOT
WORK = ROOT / 'build/parallel-f401-size/tim3-clear'
BASE = greeting.WORK
FIX = 'goz-clear-tim3-buffers'
CLEAR = 'UTIM3DMA401_$$_TIM3DMAINIT'
TIMER_CLOCK = 0x42470804
WORDS = 75


def zero_trace(cpu, stop, entry, addresses):
    events = []
    first_write = []
    steps = 0
    start, end = min(addresses)-2, max(addresses)+2*WORDS+1
    for channel, address in enumerate(addresses):
        seed = (0x1234+channel).to_bytes(2, 'little')
        cpu.mem_write(address, seed*WORDS)

    def visit(uc, _pc, _width, _):
        nonlocal steps
        steps += 1

    def observe(uc, _kind, address, width, value, _):
        if address < 0x40000000:
            events.append((address, width, value))
        else:
            assert address == TIMER_CLOCK and width == 4 and value == 1, hex(address)
            first_write.append((address, width, value))
            uc.emu_stop()

    cpu.hook_add(UC_HOOK_CODE, visit)
    cpu.hook_add(UC_HOOK_MEM_WRITE, observe, begin=start, end=end)
    cpu.hook_add(UC_HOOK_MEM_WRITE, observe, begin=0x40000000, end=0x43FFFFFF)
    cpu.reg_write(UC_ARM_REG_LR, stop | 1)
    cpu.emu_start(entry | 1, stop, count=20000)
    expected = [(address+2*index, 2, 0) for address in addresses for index in range(WORDS)]
    assert events == expected, (len(events), events[:4], events[-4:])
    assert first_write == [(TIMER_CLOCK, 4, 1)]
    assert all(cpu.mem_read(address, 2*WORDS) == bytes(2*WORDS) for address in addresses)
    normalized = [(channel, index*2, width, value)
                  for channel in range(4) for index, (_, width, value) in enumerate(events[channel*WORDS:(channel+1)*WORDS])]
    return {'bufferWrites': len(events), 'instructionsThroughFirstPeripheralWrite': steps,
            'firstPeripheralWrite': first_write[0],
            'normalizedTraceSha256': hashlib.sha256(json.dumps(normalized, separators=(',', ':')).encode()).hexdigest()}


def native(oracle):
    cpu, stop, _, _ = hx711.real32.build_native_model(oracle)
    row = oracle['artifacts']['lst']
    listing = (ROOT / row['path']).read_text(encoding='cp1251')
    entry = int(re.search(r'^_Tim3DMAInit:\n(?:;[^\n]*\n)*0x(\w+)', listing, re.M | re.I)[1], 16)
    buffers = [int(re.search(rf'^0x(200\w+)\s+\[150\]\s+_arTIM3Ch{i}\s*$', listing, re.M)[1], 16)
               for i in range(1, 5)]
    return dict(zero_trace(cpu, stop, entry, buffers), listingSha256=row['sha256'],
                imageSha256=oracle['artifacts']['bin']['sha256'])


def arm(image):
    symbols = tim3.full.symbols_at(image.with_suffix('.symbols.txt'))
    stop = symbols['PASCALMAIN']
    cpu, _ = tim3.full.adxl.prepare_image(image.read_bytes(), tim3.TARGET,
                                        flash_base=tim3.TARGET.flash_base, stop_before=stop)
    buffers = [symbols[tim3.VAR_PREFIX+f'ARTIM3CH{i}'] for i in range(1, 5)]
    return zero_trace(cpu, stop, symbols[CLEAR], buffers)


def statistics(image):
    report = json.loads((image.parent / 'build-statistics.json').read_bytes())
    entry = next(routine for routine in report['functions'] if routine['name'] == CLEAR)
    helper = next((name for name in report['functions'] if name['name'] == tim3.PREFIX+'CLEAR$TARTIM'), None)
    return {'flashBytes': report['memory']['flashUsed'], 'instructionBytes': entry['instructionBytes'],
            'clearHelperBytes': helper['instructionBytes'] if helper else 0}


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
    (prepared,), late, applied = prepare_fixed_sources([source], [original], [pwm.FIX, FIX])
    assert not late and [item['id'] for item in applied] == [pwm.FIX, FIX]
    assert list(map(len, original.splitlines(keepends=True))) == list(map(len, prepared.splitlines(keepends=True)))
    assert all(item['sha256'] == GOZ_TIM3_PWM_SHA256 for item in applied)
    reference = native(oracle['runs'][0])
    previous = json.loads((ROOT / 'reports/goz-f401-greeting.json').read_bytes())
    baseline = {}
    for row in previous['profiles']:
        profile = row['profile']
        image = BASE / profile / 'MyProject.bin'
        assert sha(image) == row['imageSha256']
        result = arm(image)
        assert reference['normalizedTraceSha256'] == result['normalizedTraceSha256']
        baseline[profile] = dict(row, statistics=statistics(image), clearTrace=result)
        print(profile, baseline[profile]['statistics'], result['instructionsThroughFirstPeripheralWrite'], flush=True)
    if args.baseline_only:
        print('native', reference['instructionsThroughFirstPeripheralWrite'])
        return
    fixes = [pwm.FIX, packing.FIX, mode_reply.FIX, greeting.FIX, FIX]
    with patch.object(tim3, 'WORK', WORK):
        profiles = tim3.compare_images(tim3.BASELINE, inputs / 'F401.mppar', extra_fixes=fixes)
    for result in profiles:
        profile = result['profile']
        before = BASE / profile / 'MyProject.bin'
        after = WORK / profile / 'MyProject.bin'
        old = baseline[profile]
        measured = arm(after)
        stats = statistics(after)
        assert measured['normalizedTraceSha256'] == reference['normalizedTraceSha256']
        assert measured['instructionsThroughFirstPeripheralWrite'] < old['clearTrace']['instructionsThroughFirstPeripheralWrite']
        assert stats['flashBytes'] < old['statistics']['flashBytes'] and stats['clearHelperBytes'] > 0
        assert result['traceSha256'] == old['traceSha256'] and result['staticRamBytes'] == old['staticRamBytes']
        assert dma2.arm_trace(after) == dma2.arm_trace(before)
        assert greeting.trace(greeting.arm(after)) == greeting.trace(greeting.arm(before))
        assert mode_reply.trace_replies(after) == mode_reply.trace_replies(before)
        assert packing.trace_packets(after) == packing.trace_packets(before)
        assert hx711.capture(hx711.make_arm_sender(after), hx711.samples()) == hx711.capture(hx711.make_arm_sender(before), hx711.samples())
        scenario = edges.SCENARIOS['simultaneous_with_serial']
        assert edges.run_burst(edges.arm_model(after), scenario) == edges.run_burst(edges.arm_model(before), scenario)
        result.pop('beforeFlashBytes')
        result.update(previousStatistics=old['statistics'], statistics=stats,
                      previousClearTrace=old['clearTrace'], clearTrace=measured)
        print(profile, stats, measured['instructionsThroughFirstPeripheralWrite'], flush=True)
    report = {'status': 'passed', 'hardwareAccessed': False, 'fix': FIX,
              'sourceSha256': GOZ_TIM3_PWM_SHA256, 'profiles': profiles, 'nativeClearTrace': reference}
    (ROOT / 'reports/goz-f401-tim3-clear.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
