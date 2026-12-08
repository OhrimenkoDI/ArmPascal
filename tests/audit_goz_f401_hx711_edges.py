"""Trace clock bursts emitted by HX711Realtime in the real main loop."""

from collections import Counter
import hashlib
import json
import re
import struct

from compat.gpio import gpio_profile
import run_goz_f401_greeting as greeting
import run_goz_f401_hx711_append as hx711
import run_goz_f401_tim3 as tim3
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_SP)


ROOT, TARGET = tim3.ROOT, tim3.TARGET
BASE = greeting.WORK
PORT = gpio_profile(TARGET.name)
CLOCKS = {PORT.resolve('GPIOA_ODR', 2, write=True): 'PA2',
          PORT.resolve('GPIOA_ODR', 11, write=True): 'PA11'}
INPUTS = {PORT.resolve(port, bit): name for port, bit, name in (
    ('GPIOA_IDR', 1, '1'), ('GPIOB_IDR', 10, '2'), ('GPIOB_IDR', 2, '3'),
    ('GPIOA_IDR', 12, 'I'), ('GPIOB_IDR', 13, 'U'))}
LANES = {'PA2': '123', 'PA11': 'IU'}
CHANNEL_BITS = {'PA2': 24, 'PA11': 25}
START = {'PA2': 'state13', 'PA11': 'stateUI'}
REALTIME = 'UHX711_$$_HX711REALTIME'
SCALES = '123UI'
SCENARIOS = {
    'simultaneous': (1, 2, 223),
    'staggered': (8, 2, 223),
    'simultaneous_with_serial': (1, 0, 223),
    'staggered_with_serial': (8, 0, 456),
}
SAMPLES = {'1': 0x800000, '2': 0x654321, '3': 0xFFFFFF, 'I': 0x1000001, 'U': 0xABCDEF}


def native_model(oracle):
    cpu, stop, entries, address = hx711.real32.build_native_model(oracle)
    row = oracle['artifacts']['lst']
    listing = (ROOT / row['path']).read_text(encoding='cp1251')
    main = listing.split('\n_main:\n', 1)[1].split('\nL_end_main:', 1)[0]
    call, = re.findall(r'^0x(\w+)\s+0x\w+\s+BL\s+_HX711Realtime\+0', main, re.M)
    send = int(re.search(r'^_SendBufUSART1DMA2:\n(?:;[^\n]*\n)*0x(\w+)', listing, re.M)[1], 16)
    return (cpu, stop, address, entries['h'], int(call, 16), send), {
        'imageSha256': oracle['artifacts']['bin']['sha256'],
        'listingSha256': row['sha256'],
    }


def arm_model(image):
    symbols = tim3.full.symbols_at(image.with_suffix('.symbols.txt'))
    cpu, stop, entries, address = hx711.real32.build_arm_model(image.read_bytes(), symbols)
    stats = json.loads((image.parent / 'build-statistics.json').read_bytes())
    main = next(routine for routine in stats['functions'] if routine['name'] == 'main')
    call, = [site['at'] for site in main['calls'] if site['target'] == symbols[REALTIME]]
    return cpu, stop, address, entries['h'], call, symbols[hx711.SEND]


def run_burst(model, scenario):
    cpu, stop, address, realtime, main_call, serial_send = model
    ui_ready, demo, adxl_step = scenario
    ascii_frames = []
    transitions = []
    data_reads = []
    pin_level = dict.fromkeys(LANES, 0)
    rising = dict.fromkeys(LANES, 0)
    input_levels = dict.fromkeys(SCALES, 0)
    tick = steps = 0
    stack = cpu.reg_read(UC_ARM_REG_SP)
    returned = []
    completed = set()

    def store(unit, name, value, width):
        cpu.mem_write(address(unit, name), value.to_bytes(width, 'little'))

    def load(unit, name, width):
        return int.from_bytes(cpu.mem_read(address(unit, name), width), 'little')

    def visit(uc, pc, _width, _):
        nonlocal steps, tick
        steps += 1
        if pc != realtime:
            return
        tick += 1
        if tick == ui_ready:
            input_levels['I'] = input_levels['U'] = 0
        completed.update(pin for pin, name in START.items() if load('h', name, 1) == 100)
        if completed == set(LANES):
            uc.emu_stop()

    def clock(uc, _operation, alias, width, value, _):
        assert width == 4 and value in (0, 1)
        pin = CLOCKS[alias]
        if pin_level[pin] == value:
            return
        transitions.append((tick, pin, value, steps))
        pin_level[pin] = value
        if value:
            data_bit = CHANNEL_BITS[pin] - 1 - rising[pin]
            for lane in LANES[pin]:
                input_levels[lane] = (SAMPLES[lane] >> data_bit) & 1 if data_bit >= 0 else 1
            rising[pin] += 1

    def read_bit(uc, _operation, alias, width, _value, _):
        assert width == 4
        lane = INPUTS[alias]
        level = input_levels[lane]
        uc.mem_write(alias, struct.pack('<I', level))
        data_reads.append((tick, lane, level))

    def ram_bit(uc, _operation, alias, width, _value, _):
        assert width == 4 and alias % 4 == 0
        byte, bit = divmod((alias - 0x22000000)//4, 8)
        value = (uc.mem_read(TARGET.ram_base+byte, 1)[0] >> bit) & 1
        uc.mem_write(alias, struct.pack('<I', value))

    def submit_frame(uc, _pc, _width, _):
        pointer = uc.reg_read(UC_ARM_REG_R0)
        size = uc.reg_read(UC_ARM_REG_R1)
        data = bytes(uc.mem_read(pointer, size))
        assert data.endswith(b' \r\n'), (tick, size, hex(uc.reg_read(UC_ARM_REG_LR)))
        ascii_frames.append((tick, size, hashlib.sha256(data).hexdigest()))
        returned.append(uc.reg_read(UC_ARM_REG_LR))
        uc.emu_stop()

    fpscr = 0x30000000
    cpu.mem_map(fpscr, 0x1000)
    cpu.mem_write(fpscr, bytes.fromhex('e1ee100a7047'))  # vmsr FPSCR,r0; bx lr
    cpu.reg_write(UC_ARM_REG_R0, 0x00C00000)
    cpu.reg_write(UC_ARM_REG_LR, stop | 1)
    cpu.emu_start(fpscr | 1, stop, count=3)
    assert cpu.reg_read(UC_ARM_REG_FPSCR) & 0x00C00000 == 0x00C00000

    store('t', 'Demo', demo, 2)
    store('a', 'Step', adxl_step, 2)
    if ui_ready != 1:
        input_levels['I'] = input_levels['U'] = 1
    for alias in CLOCKS:
        cpu.hook_add(UC_HOOK_MEM_WRITE, clock, begin=alias, end=alias)
    for alias in INPUTS:
        cpu.hook_add(UC_HOOK_MEM_READ, read_bit, begin=alias, end=alias)
    cpu.mem_map(0x22000000, TARGET.ram_bytes*32)
    cpu.hook_add(UC_HOOK_MEM_READ, ram_bit, begin=0x22000000, end=0x22000000+TARGET.ram_bytes*32-1)
    cpu.hook_add(UC_HOOK_CODE, visit)
    cpu.hook_add(UC_HOOK_CODE, submit_frame, begin=serial_send, end=serial_send)

    pc = main_call
    while True:
        cpu.emu_start(pc | 1, -1, count=100000)
        if not returned:
            break
        pc = returned.pop() & ~1
        for register in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3):
            cpu.reg_write(register, 0xA5A50000)
    assert completed == set(LANES)
    assert pin_level == dict.fromkeys(LANES, 0) and cpu.reg_read(UC_ARM_REG_SP) == stack
    assert len(ascii_frames) == int(demo == 0)
    assert rising == {pin: width+1 for pin, width in CHANNEL_BITS.items()}

    result = {}
    ranges = {}
    for pin, lanes in LANES.items():
        edges = [(t, level, count) for t, name, level, count in transitions if name == pin]
        for lane in lanes:
            bits = CHANNEL_BITS[pin]
            expected = SAMPLES[lane] | (0xFFFFFFFF << bits if SAMPLES[lane] >> (bits-1) else 0)
            result[lane] = load('h', f'HX711Res{lane}', 4)
            assert result[lane] == expected & 0xFFFFFFFF
        states = [level for _, level, _ in edges]
        assert states == [1, 0] * rising[pin]
        intervals = {polarity: Counter(b[2]-a[2] for a, b in zip(edges, edges[1:]) if a[1] == level)
                     for polarity, level in (('high', 1), ('low', 0))}
        ranges[pin] = {'rising': rising[pin],
                       **{polarity: dict(sorted(values.items())) for polarity, values in intervals.items()}}
    return {'intervals': ranges, 'transitions': transitions, 'dataReads': data_reads,
            'rawValues': result, 'computedValues': {lane: load('h', 'Tenzo'+lane, 4) for lane in SCALES},
            'serialFrames': ascii_frames, 'totalInstructions': steps}


def behavioral(trace):
    return {'transitions': [row[:3] for row in trace['transitions']],
            **{name: trace[name] for name in ('dataReads', 'rawValues', 'computedValues', 'serialFrames')}}


def main():
    oracle = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    for name in ('F401.mpas', 'uHX711.mpas', 'uADXL345Soft.mpas'):
        assert sha(ROOT / oracle['runPath'] / 'inputs' / name) == oracle['sourceHashes'][name]
    flashed = oracle['runs'][0]
    variants = {}
    for name, scenario in SCENARIOS.items():
        model, metadata = native_model(flashed)
        variants[name] = {'mPARM': run_burst(model, scenario)}

    previous = json.loads((ROOT / 'reports/goz-f401-greeting.json').read_bytes())
    for row in previous['profiles']:
        profile = row['profile']
        image = BASE / profile / 'MyProject.bin'
        assert sha(image) == row['imageSha256']
        for name, scenario in SCENARIOS.items():
            current = run_burst(arm_model(image), scenario)
            assert behavioral(current) == behavioral(variants[name]['mPARM']), name
            variants[name][profile] = current
    for name, traces in variants.items():
        print(name)
        for implementation, trace in traces.items():
            rows = {pin: {p: [min(data[p]), max(data[p])] for p in ('high', 'low')}
                    for pin, data in trace['intervals'].items()}
            print(implementation, rows, 'total instructions', trace['totalInstructions'])
    summaries = {}
    for case, traces in variants.items():
        summaries[case] = {}
        for profile, trace in traces.items():
            raw = json.dumps(trace, separators=(',', ':')).encode()
            summaries[case][profile] = {
                'traceSha256': hashlib.sha256(raw).hexdigest(),
                'behaviorSha256': hashlib.sha256(json.dumps(behavioral(trace), separators=(',', ':')).encode()).hexdigest(),
                'dataReadCount': len(trace['dataReads']),
                **{name: trace[name] for name in ('intervals', 'rawValues', 'computedValues', 'serialFrames', 'totalInstructions')},
            }
    report = {'status': 'passed', 'hardwareAccessed': False, 'native': metadata, 'cases': summaries,
              'armPascalImages': {row['profile']: row['imageSha256'] for row in previous['profiles']}}
    (ROOT / 'reports/goz-f401-hx711-edge-audit.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
