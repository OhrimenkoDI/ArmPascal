"""Verify DMA2 initialization ordering and GozStend wire payloads on ARM."""

import argparse
from itertools import product
import json
import re
import struct
from unittest.mock import patch

import apc
import run_dma_config as config
import run_goz_f401_hx711_append as hx711
import run_goz_f401_mode_reply as mode_reply
import run_goz_f401_pack_telemetry as packing
import run_goz_f401_pwm_cases as pwm
import run_goz_f401_tim3 as tim3
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_XPSR)


ROOT, TARGET = tim3.ROOT, tim3.TARGET
WORK = ROOT / 'build/parallel-f401-size/dma2-packing'
BASELINE = hx711.WORK
ENTRY = 'UUSART1DMA2P401_$$_USART1DMA2INIT'
CONFIG_BIT = 'MIKRODMACONFIGF401_$$_APCWRITEDMA2STREAMCONFIGBIT'
CONFIG_ALIAS = {config.alias(address, bit)
                for address in (config.CR5, config.CR7) for bit in range(1, 32)}


def trace_init(cpu, stop, entry, buffer, barriers=()):
    events = []
    steps = 0
    stack = cpu.reg_read(UC_ARM_REG_SP)

    def read(address, width):
        return int.from_bytes(cpu.mem_read(address, width), 'little')

    def word(address, value):
        cpu.mem_write(address, struct.pack('<I', value))

    # Power-on disabled streams with stale configuration and FIFO fields.
    for address in (config.CR5, config.CR7):
        word(address, 0x400)
        word(address+0x14, 4)

    def peripheral(uc, access, address, width, value, _):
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
        events.append(('read' if access == UC_MEM_READ else 'write',
                       address, width, 'rxBuffer' if value == buffer else value))

    def instruction(uc, address, width, _):
        nonlocal steps
        steps += 1
        if address in barriers:
            assert width == 4 and bytes(uc.mem_read(address, width)) == b'\xbf\xf3\x4f\x8f'
            events.append(('dsb',))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, peripheral, begin=0x40000000, end=0x43FFFFFF)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, peripheral, begin=0xE000E100, end=0xE000E17F)
    cpu.hook_add(UC_HOOK_CODE, instruction)
    cpu.reg_write(UC_ARM_REG_LR, stop | 1)
    cpu.emu_start(entry | 1, stop, count=20000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == stack
    writes = [event for event in events if event[0] == 'write' and event[1] in CONFIG_ALIAS]
    assert len(writes) == 39 and all(event[2] == 4 for event in writes), writes
    return {'events': events, 'configBitWrites': writes, 'instructions': steps}


def native_trace(oracle):
    cpu, stop, _, _ = hx711.real32.build_native_model(oracle)
    row = oracle['artifacts']['lst']
    listing = (ROOT / row['path']).read_text(encoding='cp1251')
    start = int(re.search(r'^_USART1DMA2init:\n(?:;[^\n]*\n)*0x(\w+)', listing, re.M)[1], 16)
    buffer = int(re.search(r'^0x(200\w+)\s+\[\d+\]\s+(?:\w*_)?UART1ResiveBuf\s*$', listing,
                           re.M | re.I)[1], 16)
    result = trace_init(cpu, stop, start, buffer)
    return dict(result, listingSha256=row['sha256'], imageSha256=oracle['artifacts']['bin']['sha256'])


def arm_trace(image):
    symbols = tim3.full.symbols_at(image.with_suffix('.symbols.txt'))
    stop = symbols['PASCALMAIN']
    cpu, _ = tim3.full.adxl.prepare_image(image.read_bytes(), TARGET, flash_base=TARGET.flash_base, stop_before=stop)
    barriers = {address for name, address in symbols.items()
                if name.endswith(('_$$_COMPLETECLOCKENABLE', '_$$_COMPLETESTREAMSETUP'))}
    buffer = symbols['U_$UUSART1DMA2P401_$$_UART1RESIVEBUF']
    return trace_init(cpu, stop, symbols[ENTRY], buffer, barriers)


def statistics(image):
    report = json.loads((image.parent / 'build-statistics.json').read_bytes())
    names = {routine['address']: routine['name'] for routine in report['functions']}
    entry = next(routine for routine in report['functions'] if routine['name'] == ENTRY)
    calls = [names.get(call['target'], '') for call in entry['calls']]
    return {'flashBytes': report['memory']['flashUsed'], 'instructionBytes': entry['instructionBytes'],
            'singleSites': sum(name.startswith(CONFIG_BIT+'$') for name in calls),
            'packedSites': sum(name.startswith(CONFIG_BIT+'S$') for name in calls)}


def check_single_config_policy(image):
    symbols = tim3.full.symbols_at(image.with_suffix('.symbols.txt'))
    stop = symbols['PASCALMAIN']
    entry = next(address for name, address in symbols.items() if name.startswith(CONFIG_BIT + '$'))
    cpu, _ = tim3.full.adxl.prepare_image(
        image.read_bytes(), TARGET, flash_base=TARGET.flash_base, stop_before=stop)
    stack = cpu.reg_read(UC_ARM_REG_SP)
    controls = {5: config.CR5, 7: config.CR7}
    common_bits = {4, 6, 10, 16, 17, 25, 26, 27}
    clear_only_bits = {5, 7, 9, 11, 12, 13, 14, 21, 22, 23, 24}
    events, halted = [], []

    def access(uc, kind, address, width, value, _):
        if kind == UC_MEM_READ:
            events.append(('read', address, width, int.from_bytes(uc.mem_read(address, width), 'little')))
        else:
            events.append(('write', address, width, value))

    def stop_at_halt(uc, _pc, _width, _):
        halted.append(True)
        uc.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, access, begin=0x40000000, end=0x43FFFFFF)
    halt = symbols['_haltproc']
    cpu.hook_add(UC_HOOK_CODE, stop_at_halt, begin=halt, end=halt)

    def verify(stream, bit, value, enabled, writable):
        events.clear()
        halted.clear()
        before = 0x400 | enabled
        for address in controls.values():
            cpu.mem_write(address, before.to_bytes(4, 'little'))
        cpu.reg_write(UC_ARM_REG_SP, stack)
        cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
        cpu.reg_write(UC_ARM_REG_R0, stream)
        cpu.reg_write(UC_ARM_REG_R1, bit)
        cpu.reg_write(UC_ARM_REG_R2, value)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(entry | 1, stop, count=250)

        expected = []
        if writable:
            address = controls[stream]
            expected.append(('read', address, 4, before))
            if not enabled:
                expected.append(('write', config.alias(address, bit), 4, value))
        assert events == expected, (stream, bit, value, enabled, events, expected)
        if writable and not enabled:
            assert not halted and cpu.reg_read(UC_ARM_REG_PC) == stop
            assert cpu.reg_read(UC_ARM_REG_SP) == stack
        else:
            assert halted == [True]

    cases = 0
    for stream, bit, value in product((0, 5, 6, 7, 8), (*range(34), 0xFFFFFFFF), (0, 1, 2, 0xFFFFFFFF)):
        writable = stream in controls and value <= 1 and (
            bit in common_bits or (stream == 5 and bit == 8) or (value == 0 and bit in clear_only_bits))
        verify(stream, bit, value, False, writable)
        cases += 1
        if writable:
            verify(stream, bit, value, True, writable)
            cases += 1
    return cases


def checks_for_guards():
    source = config.write(WORK / 'inputs' / 'DMA2BatchProbe.mpas', """program DMA2BatchProbe;
var Results: array[0..1] of DWord;
begin
  if Results[0] <> 0 then DIR0_DMA2_S7CR_bit := 1;
  CHSEL2_DMA2_S7CR_bit := 1;
  CHSEL2_DMA2_S5CR_bit := 1;
  MINC_DMA2_S5CR_bit := 1;
  TCIE_DMA2_S7CR_bit := 1;
  Results[0] := 72; Results[1] := $600D0099; while true do;
end.
""")
    a5, a7 = config.CR5, config.CR7
    events = [('read', a7, 4, 0), ('write', config.alias(a7, 27), 4, 1),
              ('read', a5, 4, 0), ('write', config.alias(a5, 27), 4, 1),
              ('read', a5, 4, 1 << 27), ('write', config.alias(a5, 10), 4, 1),
              ('read', a7, 4, 1 << 27), ('write', config.alias(a7, 4), 4, 1)]
    for profile in ('release', 'debug'):
        folder = WORK / 'guards' / profile
        apc.build(source, [], folder, profile, target=TARGET.name, libraries=[config.LIBRARY])
        values, _ = config.observe(folder, TARGET, events, image_name=source.stem)
        assert values == [72]
        interrupted = [*events[:4], ('read', a5, 4, (1 << 27) | 1)]
        assert config.observe(folder, TARGET, interrupted, image_name=source.stem, halt=True) is None
        assert check_single_config_policy(folder / (source.stem + '.bin')) == 756


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-only', action='store_true')
    args = parser.parse_args()
    native = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    native_ref = native_trace(native['runs'][0])
    inputs = ROOT / native['runPath'] / 'inputs'
    for name, digest in native['sourceHashes'].items():
        assert sha(inputs / name) == digest
    previous = json.loads((ROOT / 'reports/goz-f401-hx711-append.json').read_bytes())
    baseline = {}
    for row in previous['profiles']:
        profile = row['profile']
        image = BASELINE / profile / 'MyProject.bin'
        assert sha(image) == row['imageSha256']
        trace = arm_trace(image)
        assert trace['configBitWrites'] == native_ref['configBitWrites']
        baseline[profile] = dict(row, trace=trace, statistics=statistics(image))
        print(profile, trace['instructions'], len(trace['events']), baseline[profile]['statistics'], flush=True)
    if args.baseline_only:
        print('native', native_ref['instructions'], len(native_ref['events']), flush=True)
        return
    with patch.object(tim3, 'WORK', WORK):
        profiles = tim3.compare_images(tim3.BASELINE, inputs / 'F401.mppar',
                                      extra_fixes=[pwm.FIX, packing.FIX, mode_reply.FIX])
    for result in profiles:
        profile = result['profile']
        before = BASELINE / profile / 'MyProject.bin'
        after = WORK / profile / 'MyProject.bin'
        old = baseline[profile]
        trace = arm_trace(after)
        stats = statistics(after)
        assert trace['events'] == old['trace']['events']
        assert result['traceSha256'] == old['traceSha256']
        assert result['staticRamBytes'] == old['staticRamBytes']
        assert stats['flashBytes'] < old['statistics']['flashBytes']
        assert (stats['singleSites'], stats['packedSites']) == (1, 5), stats
        assert mode_reply.trace_replies(after) == mode_reply.trace_replies(before)
        assert packing.trace_packets(after) == packing.trace_packets(before)
        assert hx711.capture(hx711.make_arm_sender(after), hx711.samples()) == previous['nativeFrames']
        result.pop('beforeFlashBytes')
        result.update(previousStatistics=old['statistics'], statistics=stats,
                      previousInstructions=old['trace']['instructions'], uartInit=trace)
        print(profile, trace['instructions'], stats, flush=True)

    checks_for_guards()
    probe = {'images': [], 'inputHashes': {}, 'negative': []}
    with patch.object(config, 'WORK', WORK / 'probe'):
        config.positive(probe)
        config.negative(probe)
    report = {'status': 'passed', 'hardwareAccessed': False,
              'nativeUartInit': native_ref, 'profiles': profiles,
              'guardCases': 4, 'dmaProbes': len(probe['images']), 'rejections': len(probe['negative'])}
    (ROOT / 'reports/goz-f401-dma2-packing.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
