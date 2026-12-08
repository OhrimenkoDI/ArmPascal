"""Check Dev1585 command byte stores, decoder calls and emitted wire frames."""

import argparse
from functools import reduce
from itertools import product
import json
from operator import xor
import random
import re
from unittest.mock import patch

from compat.fixes import GOZ_TELEMETRY_SHA256, GOZ_TIM3_PWM_SHA256, prepare_fixed_sources
import audit_goz_f401_hx711_edges as edges
import run_goz_f401_dma2_packing as dma2
import run_goz_f401_greeting as greeting
import run_goz_f401_hx711_append as hx711
import run_goz_f401_mode_reply as mode_reply
import run_goz_f401_pack_telemetry as packing
import run_goz_f401_pwm_cases as pwm
import run_goz_f401_tim3 as tim3
import run_goz_f401_tim3_clear as clear
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_SP)


ROOT = tim3.ROOT
WORK = ROOT / 'build/parallel-f401-size/direct-command-bytes'
BASE = clear.WORK
FIX = 'goz-direct-command-bytes'
ENTRIES = {'pwm': tim3.PREFIX+'SETPWMTIMER$WORD$WORD$WORD$WORD',
           'mode': mode_reply.TIMER, 'send': packing.SEND, 'receive': mode_reply.ENTRY}
NATIVE_ENTRIES = {'pwm': 'SetPWMTimer', 'mode': 'SetRegTimer',
                  'send': 'SendBufUSART1DMA2', 'receive': 'TransDev1585Data'}
SCALARS = {'mode': (tim3.VAR_PREFIX+'REGRAB', '_RegRab', 4),
           'fastStop': ('U_$UTIMER401_$$_TIMERONLINEFASTSTOP', '_TimerOnlineFastStop', 2),
           'state': ('U_$DEV1585_$$_STATE', 'Dev1585_state', 1)}
SCALARS.update({f'w{i}': (f'U_$DEV1585_$$_VARW{i}', f'Dev1585_varW{i}', 2) for i in range(1, 5)})
REGS = UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3


def requests():
    randomizer = random.Random(1585)
    words = [(0, 1, 0x8000, 0xFFFF), (0x1234, 0x3456, 0x5678, 0x789A), (65535,)*4]
    words += [tuple(randomizer.getrandbits(16) for _ in range(4)) for _ in range(13)]
    wanted = [(6, mode.to_bytes(4, 'little')) for mode in mode_reply.MODES]
    wanted += [(3, b''.join(value.to_bytes(2, 'little') for value in packet)) for packet in words]
    wanted += [(function, b'') for function in (0, 1, 2, 0xFF)]
    wanted += [(6, b'\x11\x33\x55'), (6, b'12345678'), (3, b'1234'), (0xFF, b'12345678')]
    return [(function, payload, good_crc) for (function, payload), good_crc in product(wanted, (True, False))]


def native_model(oracle):
    cpu, stop, _, _ = hx711.real32.build_native_model(oracle)
    row = oracle['artifacts']['lst']
    listing = (ROOT / row['path']).read_text(encoding='cp1251')

    def address(name):
        return int(re.search(rf'^0x(200\w+)\s+\[\d+\]\s+{name}\s*$', listing, re.M | re.I)[1], 16)

    entries = {key: int(re.search(rf'^_{name}:\n(?:;[^\n]*\n)*0x(\w+)', listing, re.M)[1], 16)
               for key, name in NATIVE_ENTRIES.items()}
    storage = {key: (address(name), width) for key, (_, name, width) in SCALARS.items()}
    return cpu, stop, entries, storage, address('Dev1585_arData')


def arm_model(image):
    symbols = tim3.full.symbols_at(image.with_suffix('.symbols.txt'))
    cpu, stop, _, _ = hx711.real32.build_arm_model(image.read_bytes(), symbols)
    entries = {key: symbols[name] for key, name in ENTRIES.items()}
    storage = {key: (symbols[name], width) for key, (name, _, width) in SCALARS.items()}
    return cpu, stop, entries, storage, symbols['U_$DEV1585_$$_ARDATA']


def trace(model):
    cpu, stop, entries, storage, source = model
    stack = cpu.reg_read(UC_ARM_REG_SP)
    initial = bytes(cpu.mem_read(tim3.TARGET.ram_base, tim3.TARGET.ram_bytes))
    pending, events, byte_io = [], [], []
    instructions = 0

    def instruction(_uc, _pc, _width, _user):
        nonlocal instructions
        instructions += 1

    def call(uc, pc, _width, _):
        arguments = [uc.reg_read(register) for register in REGS]
        if pc == entries['send']:
            pointer, count = arguments[:2]
            events.append(('send', bytes(uc.mem_read(pointer, count)).hex()))
        elif pc == entries['pwm']:
            events.append(('pwm', *(value & 0xFFFF for value in arguments)))
        else:
            assert pc == entries['mode']
            events.append(('mode', arguments[0]))
        pending.append(uc.reg_read(UC_ARM_REG_LR))
        uc.emu_stop()

    def read(uc, _kind, address, width, _value, _):
        assert width == 1
        byte_io.append(('read', address-source, int(uc.mem_read(address, width)[0])))

    for name in ('pwm', 'mode', 'send'):
        cpu.hook_add(UC_HOOK_CODE, call, begin=entries[name], end=entries[name])
    for name in ('mode', 'w1', 'w2', 'w3', 'w4'):
        location, width = storage[name]

        def observe(_uc, _kind, address, size, value, _user, field=name, base=location):
            assert size == 1
            byte_io.append(('write', field, address-base, value))

        cpu.hook_add(UC_HOOK_MEM_WRITE, observe, begin=location, end=location+width-1)
    cpu.hook_add(UC_HOOK_MEM_READ, read, begin=source, end=source+7)
    cpu.hook_add(UC_HOOK_CODE, instruction)
    cases, timings = [], {}
    for function, payload, good_crc in requests():
        cpu.mem_write(tim3.TARGET.ram_base, initial)
        for name, (location, width) in storage.items():
            if name != 'state':
                cpu.mem_write(location, bytes([0xA5])*width)
        packet = bytes((len(payload), function)) + payload
        packet = b'$R<' + packet + bytes([reduce(xor, packet) ^ int(not good_crc)])
        events.clear()
        byte_io.clear()
        instructions = 0
        for byte in packet:
            cpu.reg_write(UC_ARM_REG_SP, stack)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.reg_write(UC_ARM_REG_R0, byte)
            pc = entries['receive']
            while pc != stop:
                cpu.emu_start(pc | 1, stop, count=20000)
                if pending:
                    pc = pending.pop() & ~1
                    for register in REGS:
                        cpu.reg_write(register, 0xA5A50000)
                else:
                    pc = cpu.reg_read(UC_ARM_REG_PC)
                    assert pc == stop
            assert cpu.reg_read(UC_ARM_REG_SP) == stack
        states = {name: int.from_bytes(cpu.mem_read(location, width), 'little')
                  for name, (location, width) in storage.items()}
        assert states['state'] == 0
        expected, operation = [], None
        if good_crc and function == 6 and len(payload) == 4:
            for i, value in enumerate(payload):
                expected += [('read', i, value), ('write', 'mode', i, value)]
            mode = int.from_bytes(payload, 'little')
            assert states['mode'] == mode and events[-1] == ('mode', mode)
            operation = 'mode'
        elif good_crc and function == 3 and len(payload) == 8:
            for i, value in enumerate(payload):
                expected += [('read', i, value), ('write', f'w{i//2+1}', i%2, value)]
            words = [int.from_bytes(payload[i:i+2], 'little') for i in range(0, 8, 2)]
            assert events[0] == ('pwm', *words) and len(events) == 2
            assert states['fastStop'] == 5
            assert [states[f'w{i}'] for i in range(1, 5)] == words
            packet = bytes.fromhex(events[1][1])
            assert len(packet) == 64 and packet[63] == reduce(xor, packet[3:63])
            operation = 'pwm'
        elif good_crc and function in (0, 1, 2) and len(payload) == 0:
            assert len(events) == 1 and events[0][0] == 'send'
        else:
            assert not events
        assert byte_io == expected, (function, payload.hex(), good_crc, byte_io, expected)
        if operation:
            timings.setdefault(operation, []).append(instructions)
        cases.append({'function': function, 'payload': payload.hex(), 'validCrc': good_crc,
                      'state': states, 'events': events.copy(), 'byteIo': byte_io.copy()})
    return cases, {key: [min(values), max(values)] for key, values in timings.items()}


def statistics(image):
    report = json.loads((image.parent / 'build-statistics.json').read_bytes())
    indexed = {routine['address']: routine['name'] for routine in report['functions']}
    entry = next(routine for routine in report['functions'] if routine['name'] == mode_reply.ENTRY)
    calls = [indexed.get(call['target'], '') for call in entry['calls']]
    return {'flashBytes': report['memory']['flashUsed'], 'instructionBytes': entry['instructionBytes'],
            'byteSlotSites': sum('MIKROBYTESLOT' in name for name in calls)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-only', action='store_true')
    args = parser.parse_args()
    oracle = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    inputs = ROOT / oracle['runPath'] / 'inputs'
    for name, digest in oracle['sourceHashes'].items():
        assert sha(inputs / name) == digest
    sources = [inputs / name for name in ('Dev1585.mpas', 'uTim3DMA401.mpas')]
    originals = [path.read_bytes().decode('cp1251') for path in sources]
    fixes = [pwm.FIX, clear.FIX, packing.FIX, mode_reply.FIX, greeting.FIX, FIX]
    prepared, late, applied = prepare_fixed_sources(sources, originals, fixes)
    assert not late and [item['id'] for item in applied] == fixes
    assert applied[-1]['sha256'] == GOZ_TELEMETRY_SHA256
    assert list(applied[-1]['requirements'].values()) == [GOZ_TIM3_PWM_SHA256]
    for before, after in zip(originals, prepared, strict=True):
        assert list(map(len, before.splitlines(keepends=True))) == list(map(len, after.splitlines(keepends=True)))
    reference, native_timings = trace(native_model(oracle['runs'][0]))
    previous = json.loads((ROOT / 'reports/goz-f401-tim3-clear.json').read_bytes())
    baseline = {}
    for row in previous['profiles']:
        profile = row['profile']
        image = BASE / profile / 'MyProject.bin'
        assert sha(image) == row['imageSha256']
        actual, timings = trace(arm_model(image))
        assert actual == reference, next((old, new) for old, new in zip(reference, actual) if old != new)
        baseline[profile] = dict(row, statistics=statistics(image), timings=timings)
        print(profile, baseline[profile]['statistics'], timings, flush=True)
    if args.baseline_only:
        print('native:', len(reference), 'commands', native_timings)
        return
    with patch.object(tim3, 'WORK', WORK):
        profiles = tim3.compare_images(tim3.BASELINE, inputs / 'F401.mppar', extra_fixes=fixes)
    for result in profiles:
        profile = result['profile']
        before = BASE / profile / 'MyProject.bin'
        after = WORK / profile / 'MyProject.bin'
        old = baseline[profile]
        measured, timings = trace(arm_model(after))
        stats = statistics(after)
        assert measured == reference and stats['flashBytes'] < old['statistics']['flashBytes']
        assert old['statistics']['byteSlotSites'] == 12 and stats['byteSlotSites'] == 0
        assert all(timings[operation][1] < old['timings'][operation][1] for operation in ('mode', 'pwm'))
        assert result['traceSha256'] == old['traceSha256'] and result['staticRamBytes'] == old['staticRamBytes']
        assert dma2.arm_trace(after) == dma2.arm_trace(before)
        assert greeting.trace(greeting.arm(after)) == greeting.trace(greeting.arm(before))
        assert clear.arm(after) == clear.arm(before)
        assert packing.trace_packets(after) == packing.trace_packets(before)
        assert hx711.capture(hx711.make_arm_sender(after), hx711.samples()) == hx711.capture(hx711.make_arm_sender(before), hx711.samples())
        scenario = edges.SCENARIOS['simultaneous_with_serial']
        assert edges.run_burst(edges.arm_model(after), scenario) == edges.run_burst(edges.arm_model(before), scenario)
        result.pop('beforeFlashBytes')
        result.update(previousStatistics=old['statistics'], statistics=stats,
                      previousInstructions=old['timings'], instructions=timings)
        print(profile, stats, timings, flush=True)
    report = {'status': 'passed', 'hardwareAccessed': False, 'fix': FIX,
              'sourceSha256': GOZ_TELEMETRY_SHA256, 'timerModuleSha256': GOZ_TIM3_PWM_SHA256,
              'profiles': profiles, 'nativeInstructions': native_timings, 'requests': reference}
    (ROOT / 'reports/goz-f401-command-bytes.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
