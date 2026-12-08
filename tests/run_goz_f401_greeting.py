"""Compare the Dev1585 greetings, delays and input priority with mPARM."""

import argparse
import hashlib
import json
import re
from unittest.mock import patch

from compat.fixes import GOZ_TELEMETRY_SHA256, prepare_fixed_sources
import run_goz_f401_dma2_packing as dma2
import run_goz_f401_hx711_append as hx711
import run_goz_f401_mode_reply as mode_reply
import run_goz_f401_pack_telemetry as packing
import run_goz_f401_pwm_cases as pwm
import run_goz_f401_tim3 as tim3
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_R7, UC_ARM_REG_SP)


ROOT = tim3.ROOT
WORK = ROOT / 'build/parallel-f401-size/dev1585-greeting'
BASE = dma2.WORK
FIX = 'goz-share-greeting'
SEND, RECEIVER = packing.SEND, mode_reply.ENTRY
ENTRY = 'DEV1585_$$_DEV1585REALTIME'
DELAY = 'MIKRODELAYF401_$$_DELAY_MS$INT64'
START, END, RX = 'UART1StrBuf', 'UART1EndBuf', 'UART1ResiveBuf'
ON, HELLO, DEMO = 'TimerOnline', 'TimerHello', 'Demo'
FIELDS = (START, END, ON, HELLO, DEMO)
SIZES = dict(zip(FIELDS, (1, 1, 2, 2, 2)))
GPIO_IDR = 0x40020410
DTR_ALIAS = 0x42408220
SCENARIOS = {
    'idle': (0, 0, 0, 0, 0, 0),
    'first_hello': (0, 0, 0, 0, 0, 2),
    'last_hello': (0, 0, 0, 0, 0, 1),
    'online_delay': (0, 0, 0, 1, 0, 2),
    'hello_delay': (0, 0, 0, 0, 1, 2),
    'dtr_suppresses_hello': (5, 5, 1, 0, 0, 1),
    'input_preempts_dtr': (6, 5, 1, 0, 3, 0),
    'input_wraps': (0, 129, 1, 9, 3, 1),
}


def native(oracle):
    cpu, stop, _, _ = hx711.real32.build_native_model(oracle)
    row = oracle['artifacts']['lst']
    listing = (ROOT / row['path']).read_text(encoding='cp1251')

    def entry(name):
        return int(re.search(rf'^_{name}:\n(?:;[^\n]*\n)*0x(\w+)', listing, re.M | re.I)[1], 16)

    fields = {name: int(re.search(rf'^0x(200\w+)\s+\[\d+\]\s+_{name}\s*$', listing, re.M)[1], 16)
              for name in (*FIELDS, RX)}
    segment = listing.split('\n_Dev1585RealTime:\n', 1)[1].split('; end of _Dev1585RealTime', 1)[0]
    loops = [int(value, 16) for value in re.findall(r'^0x(\w+)\s+0x\w+\s+SUBS\s+R7, R7, #1', segment, re.M)]
    assert len(loops) == 6 and segment.count('Delay_ms(10)') == 6
    return (cpu, stop, fields, entry('Dev1585RealTime'), entry('SendBufUSART1DMA2'),
            entry('TransDev1585Data'), loops, None)


def arm(image):
    symbols = tim3.full.symbols_at(image.with_suffix('.symbols.txt'))
    cpu, stop, _, _ = hx711.real32.build_arm_model(image.read_bytes(), symbols)
    fields = {name: symbols[f'U_$UUSART1DMA2P401_$$_{name.upper()}'] for name in (START, END, RX)}
    fields.update({name: symbols[f'U_$UTIMER401_$$_{name.upper()}'] for name in (ON, HELLO, DEMO)})
    return cpu, stop, fields, symbols[ENTRY], symbols[SEND], symbols[RECEIVER], (), symbols[DELAY]


def trace(model):
    cpu, stop, fields, entry, send, receive, native_loops, delay = model
    stack = cpu.reg_read(UC_ARM_REG_SP)
    initial = bytes(cpu.mem_read(tim3.TARGET.ram_base, tim3.TARGET.ram_bytes))
    pending, events = [], []
    instructions = 0

    def instruction(_, _address, _width, _user):
        nonlocal instructions
        instructions += 1

    def stub(uc, pc, _width, _):
        first = uc.reg_read(UC_ARM_REG_R0)
        second = uc.reg_read(UC_ARM_REG_R1)
        if pc == send:
            payload = bytes(uc.mem_read(first, second))
            assert 0 < second <= 255 and b'\0' not in payload and payload.endswith(b'\r\n')
            assert bytes(uc.mem_read(first+second, 1)) == b'\0'
            events.append(('send', second, hashlib.sha256(payload).hexdigest()))
        elif pc == receive:
            events.append(('receive', first))
        else:
            assert pc == delay and second == 0
            events.append(('delayMs', first))
        pending.append(uc.reg_read(UC_ARM_REG_LR))
        uc.emu_stop()

    def native_delay(uc, _pc, _width, _):
        # The native MOVW/MOVT load 0x445BE for each inline wait. Accelerate
        # only the count-down; the final SUBS and its flags still execute.
        assert uc.reg_read(UC_ARM_REG_R7) == 0x445BE
        events.append(('delayMs', 10))
        uc.reg_write(UC_ARM_REG_R7, 1)

    cpu.hook_add(UC_HOOK_CODE, instruction)
    for address in (send, receive, delay):
        if address is not None:
            cpu.hook_add(UC_HOOK_CODE, stub, begin=address, end=address)
    for address in native_loops:
        cpu.hook_add(UC_HOOK_CODE, native_delay, begin=address, end=address)

    verified, counts = {}, {}
    for case, (head, tail, dtr, online, hello, demo) in SCENARIOS.items():
        cpu.mem_write(tim3.TARGET.ram_base, initial)
        cpu.mem_write(GPIO_IDR, (dtr << 8).to_bytes(4, 'little'))
        cpu.mem_write(DTR_ALIAS, dtr.to_bytes(4, 'little'))
        for name, value in zip(FIELDS, (head, tail, online, hello, demo)):
            cpu.mem_write(fields[name], value.to_bytes(SIZES[name], 'little'))
        cpu.mem_write(fields[RX]+tail, b'\x5A')
        events.clear()
        instructions = 0
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        pc = entry
        while pc != stop:
            cpu.emu_start(pc | 1, stop, count=20000)
            if pending:
                pc = pending.pop() & ~1
                for register in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3):
                    cpu.reg_write(register, 0xA5A50000)
            else:
                pc = cpu.reg_read(UC_ARM_REG_PC)
                assert pc == stop
        assert cpu.reg_read(UC_ARM_REG_SP) == stack
        state = [int.from_bytes(cpu.mem_read(fields[name], SIZES[name]), 'little') for name in FIELDS]
        if head != tail:
            assert events == [('receive', 0x5A)]
            expected = [head, (tail+1) % 130, 25, hello, 2]
        elif dtr:
            assert not events
            expected = [head, tail, 5, 5, 2]
        elif not online and not hello and demo:
            assert [event[0] for event in events] == ['send', 'delayMs']*6
            assert events[1::2] == [('delayMs', 10)]*6
            expected = [head, tail, 0, 250, demo-1]
        else:
            assert not events
            expected = [head, tail, online, hello, demo]
        assert state == expected, (case, state, expected)
        verified[case] = dict(events=events.copy(), state=state)
        counts[case] = instructions
    return verified, counts


def statistics(image):
    report = json.loads((image.parent / 'build-statistics.json').read_bytes())
    names = {routine['address']: routine['name'] for routine in report['functions']}
    entry = next(routine for routine in report['functions'] if routine['name'] == ENTRY)
    calls = [names.get(call['target'], '') for call in entry['calls']]
    return {'flashBytes': report['memory']['flashUsed'], 'instructionBytes': entry['instructionBytes'],
            'lengthSites': sum('MIKROSTRINGLENGTH' in call for call in calls),
            'sendSites': calls.count(SEND), 'delaySites': calls.count(DELAY)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-only', action='store_true')
    args = parser.parse_args()
    oracle = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    inputs = ROOT / oracle['runPath'] / 'inputs'
    for name, digest in oracle['sourceHashes'].items():
        assert sha(inputs / name) == digest
    source = inputs / 'Dev1585.mpas'
    original = source.read_bytes().decode('cp1251')
    fixes = [packing.FIX, mode_reply.FIX, FIX]
    (prepared,), late, applied = prepare_fixed_sources([source], [original], fixes)
    assert not late and [item['id'] for item in applied] == fixes
    assert list(map(len, original.splitlines(keepends=True))) == list(map(len, prepared.splitlines(keepends=True)))
    assert all(item['sha256'] == GOZ_TELEMETRY_SHA256 for item in applied)
    reference, native_instructions = trace(native(oracle['runs'][0]))
    previous = json.loads((ROOT / 'reports/goz-f401-dma2-packing.json').read_bytes())
    baseline = {}
    for row in previous['profiles']:
        profile = row['profile']
        image = BASE / profile / 'MyProject.bin'
        assert sha(image) == row['imageSha256']
        result, instructions = trace(arm(image))
        assert result == reference
        baseline[profile] = dict(row, statistics=statistics(image), instructions=instructions)
        print(profile, baseline[profile]['statistics'], instructions['first_hello'], flush=True)
    if args.baseline_only:
        print('native', native_instructions['first_hello'],
              'payload lengths', [event[1] for event in reference['first_hello']['events'][::2]])
        return
    with patch.object(tim3, 'WORK', WORK):
        profiles = tim3.compare_images(tim3.BASELINE, inputs / 'F401.mppar',
                                      extra_fixes=[pwm.FIX, *fixes])
    for result in profiles:
        profile = result['profile']
        before = BASE / profile / 'MyProject.bin'
        after = WORK / profile / 'MyProject.bin'
        old = baseline[profile]
        verified, instructions = trace(arm(after))
        stats = statistics(after)
        assert verified == reference and stats['flashBytes'] < old['statistics']['flashBytes']
        assert (stats['lengthSites'], stats['sendSites'], stats['delaySites']) == (0, 1, 1)
        assert instructions['first_hello'] < old['instructions']['first_hello']
        assert result['traceSha256'] == old['traceSha256'] and result['staticRamBytes'] == old['staticRamBytes']
        assert dma2.arm_trace(after) == dma2.arm_trace(before)
        assert mode_reply.trace_replies(after) == mode_reply.trace_replies(before)
        assert packing.trace_packets(after) == packing.trace_packets(before)
        assert hx711.capture(hx711.make_arm_sender(after), hx711.samples()) == hx711.capture(hx711.make_arm_sender(before), hx711.samples())
        result.pop('beforeFlashBytes')
        result.update(previousStatistics=old['statistics'], statistics=stats,
                      previousInstructions=old['instructions'], instructions=instructions)
        print(profile, stats, instructions['first_hello'], flush=True)
    report = {'status': 'passed', 'hardwareAccessed': False, 'fix': FIX,
              'sourceSha256': GOZ_TELEMETRY_SHA256, 'profiles': profiles,
              'nativeInstructionsWithoutDelayLoops': native_instructions, 'scenarios': reference}
    (ROOT / 'reports/goz-f401-greeting.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
