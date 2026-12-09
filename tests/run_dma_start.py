"""Verify F401 DMA2 USART1 start against ordered ARM MMIO and DSB evidence."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError
from compat.targets import TARGETS
from emulator_version import engine_info
import run_dma_buffers as buffers
import run_dma_config as config
import run_serial_reads as serial
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/dma-start'
NAME = 'DMAStartProbe'
SOURCE = '''program DMAStartProbe;
var InBuffer, OutBuffer:array[128+1] of Char;
    RawSource:array[0..1] of Byte;
    ReadIndex, WriteIndex:Byte;
    Results:array[0..1] of DWord;
procedure Send(Source:^Byte; Count:DWord);
begin
  memcpy(@OutBuffer,Source,Count);
  DMA2_S7M0AR:=@OutBuffer;
  DMA2_S7NDTR:=Count;
  EN_DMA2_S7CR_bit:=1;
end;
begin
  RCC_AHB1ENR.DMA2EN:=1;
  DMA2_S5M0AR:=@InBuffer;
  DMA2_S5NDTR:=128;
  ReadIndex:=0;
  WriteIndex:=0;
  EN_DMA2_S5CR_bit:=1;
  RawSource[0]:=17; RawSource[1]:=29;
  Send(@RawSource,2);
  Results[0]:=Byte(OutBuffer[1]);
  Results[1]:=$600D0099; while true do;
end.
'''
CR5, CR7 = config.CR5, config.CR7
SR_HI, CLEAR_HI = 0x40026404, 0x4002640C


def uart_stream_events(cr, buffer_address, count, receive, failure=None):
    """Independent ordered expectation from RM0368 byte-mode register fields."""
    flags = 0xF40 if receive else 0xF400000
    error = 0x200 if receive else 0x2000000
    complete = 0xC00 if receive else 0xC000000
    unrelated = 0xF400000 if receive else 0xF40
    cr_value = (4 << 25) | (3 << 16) | (1 << 10) | (1 << 4)
    cr_value |= (1 << 8) if receive else (1 << 6)
    guards = [
        (cr, cr_value), (cr+20, 0x21), (cr+8, 0x40011004),
        (cr+12, buffer_address), (cr+4, count),
        (0x4001100C, 0x200C), (0x40011014, 0xC0), (SR_HI, complete | unrelated),
    ]
    events = []
    for i, (address, value) in enumerate(guards):
        if failure is not None and i == failure[0]:
            events.append(('read', address, 4, failure[1] or (value | error)))
            return events
        events.append(('read', address, 4, value))
    return [*events, ('write', CLEAR_HI, 4, flags), ('dsb',), ('write', config.alias(cr, 0), 4, 1)]


def observe_cases(out, target):
    symbols = {p[2]: int(p[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines() if len(p:=line.split()) == 3}
    inlet = next(v for k, v in symbols.items() if k.endswith('_$$_INBUFFER'))
    outlet = next(v for k, v in symbols.items() if k.endswith('_$$_OUTBUFFER'))
    rx_setup = [('write', config.alias(config.RCC, 22), 4, 1), ('dsb',), ('read', CR5, 4, 0),
                ('write', CR5+12, 4, inlet), ('write', CR5+4, 4, 128)]
    tx_setup = [('read', CR7, 4, 0), ('read', CR7, 4, 0),
                ('write', CR7+12, 4, outlet), ('write', CR7+4, 4, 2)]
    rx_start = uart_stream_events(CR5, inlet, 128, True)
    tx_start = uart_stream_events(CR7, outlet, 2, False)
    success = config.observe(out, target, [*rx_setup, *rx_start, *tx_setup, *tx_start], image_name=NAME)
    assert success[0] == [29]
    cases = [{'case': 'rx-and-tx', 'trace': [*rx_setup, *rx_start, *tx_setup, *tx_start],
              'values': success[0], 'execution': success[1]}]
    failures = [
        ('rx-active-at-start', True, (0, 0x08030511)),
        ('rx-wrong-channel', True, (0, 0x06030510)),
        ('rx-halfword', True, (0, 0x08032510)),
        ('rx-fifo', True, (1, 0x25)),
        ('rx-other-par', True, (2, 0x40004404)),
        ('rx-other-buffer', True, (3, inlet+2)),
        ('rx-other-count', True, (4, 127)),
        ('rx-uart-parity', True, (5, 0x240C)),
        ('rx-uart-no-dmar', True, (6, 0x80)),
        ('rx-error', True, (7, None)),
        ('tx-circular', False, (0, 0x08030550)),
        ('tx-uart-no-dmat', False, (6, 0x40)),
        ('tx-error', False, (7, None)),
    ]
    for case, receive, failure in failures:
        if receive:
            events = [*rx_setup, *uart_stream_events(CR5, inlet, 128, True, failure)]
        else:
            events = [*rx_setup, *rx_start, *tx_setup, *uart_stream_events(CR7, outlet, 2, False, failure)]
        config.observe(out, target, events, halt=True, image_name=NAME)
        cases.append({'case': case, 'trace': events, 'haltedBeforeEnablingAffectedStream': True})
    return cases


def negative(report):
    paths = [
        ('bare-enable', 'EN_DMA2_S5CR_bit:=1;'),
        ('split-path', 'DMA2_S5M0AR:=@B;DMA2_S5NDTR:=1;if X then EN_DMA2_S5CR_bit:=1;'),
        ('changed-count', 'DMA2_S5M0AR:=@B;DMA2_S5NDTR:=N;N:=0;EN_DMA2_S5CR_bit:=1;'),
        ('different-stream', 'DMA2_S5M0AR:=@B;DMA2_S5NDTR:=1;EN_DMA2_S7CR_bit:=1;'),
    ]
    for case, body in paths:
        source = config.write(WORK/'negative'/f'{case}.mpas',
                              'program Negative; var B:array[16] of Char; X:Boolean; N:DWord;\nbegin '+body+' end.\n')
        out = WORK/'negative-output'/case
        try:
            apc.build(source, [], out, 'debug', target='STM32F401CC', libraries=buffers.LIBRARIES)
        except CompatibilityError as exc:
            assert exc.code == 'MP030' and 'Starting a DMA stream' in exc.message, str(exc)
            assert not (out/'build-result.json').exists()
            report['negative'].append({'case': case, 'diagnostic': str(exc)})
        else:
            raise AssertionError(case)


def relative_buffer_trace(trace):
    # Both images already verified the programmed address against their own symbols.
    return [(*event[:3], 'buffer')
            if len(event) == 4 and event[1] in (CR5 + 12, CR7 + 12)
            else tuple(event) for event in trace]


def regressions(report, include_project_attempt):
    baseline = ROOT/'reports/dma-buffers-validation.json'
    old = json.loads(baseline.read_bytes())
    current = {'images': [], 'inputHashes': {}, 'negative': []}
    with patch.object(buffers, 'WORK', WORK/'buffer-regressions'):
        buffers.positive(current)
        buffers.negative(current)
    references = {(image['target'], image['profile']): image for image in old['images']}
    assert references.keys() == {(image['target'], image['profile']) for image in current['images']}
    for image in current['images']:
        reference = references[image['target'], image['profile']]
        for before, after in zip(reference['scenarios'], image['scenarios'], strict=True):
            assert relative_buffer_trace(after['trace']) == relative_buffer_trace(before['trace'])
            for key in ('case', 'copiedBytes', 'values'):
                assert after[key] == before[key], (image['target'], image['profile'], key)
    report['bufferRegression'] = {'baselineSha256': sha(baseline), 'imagesCompared': len(current['images']),
                                  'scenariosRepeated': sum(len(row['scenarios']) for row in current['images'])}
    report['bufferNegative'] = current['negative']
    if include_project_attempt:
        with patch.object(serial, 'WORK', WORK/'project-attempt'):
            serial.project_attempt(report, extra_libraries=[config.LIBRARY, buffers.LIBRARY],
                                   expected=(None, 108, 'Identifier not found "UART1_Init_Advanced"'))



def goz_send_trace(image, count, medium, offset, *, aligned_copy=False):
    from run_goz_f401_tim3 import TARGET, full
    from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
    from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                                   UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP)

    symbols = full.symbols_at(image.with_suffix('.symbols.txt'))
    stop = symbols['PASCALMAIN']
    cpu, _ = full.adxl.prepare_image(
        image.read_bytes(), TARGET, flash_base=TARGET.flash_base, stop_before=stop)
    send = symbols['UUSART1DMA2P401_$$_SENDBUFUSART1DMA2$PBYTE$LONGWORD']
    barrier = symbols['MIKRODMABUFFERSF401_$$_COMPLETESTREAMSETUP']
    destination = symbols['U_$UUSART1DMA2P401_$$_UART1SENDBUFSEND']
    source_base = TARGET.ram_base + 0x8000 if medium == 'SRAM' else TARGET.flash_base + TARGET.flash_bytes - 256
    source = source_base + offset
    if aligned_copy:
        send = symbols['MIKRODMABUFFERSF401_$$_APCCOPYDMA2BUFFER$POINTER$POINTER$LONGWORD$LONGWORD']
        destination = TARGET.ram_base + 0x8100
    payload = bytes((7 + index * 149) & 255 for index in range(count))
    cpu.mem_write(source, payload)
    cpu.mem_write(destination, b'\xA5' * 130)
    start = uart_stream_events(CR7, destination, count, False)
    expected = [
        *([start[0]] * 3),
        ('write', CR7+12, 4, destination), ('write', CR7+4, 4, count),
        *start,
    ]
    if aligned_copy:
        expected = [start[0]]
    events = []
    reads, writes = [], []
    steps = 0

    def observe(uc, access, address, width, value, _):
        assert len(events) < len(expected), (hex(address), width, value)
        event = expected[len(events)]
        if access == UC_MEM_READ:
            assert event[:3] == ('read', address, width), (event, hex(address), width)
            uc.mem_write(address, event[3].to_bytes(4, 'little'))
        else:
            assert event == ('write', address, width, value), (event, hex(address), width, value)
        events.append(event)

    def executed(uc, pc, width, _):
        nonlocal steps
        steps += 1
        if pc == barrier:
            assert bytes(uc.mem_read(pc, width)) == b'\xbf\xf3\x4f\x8f'
            events.append(('dsb',))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe,
                 begin=0x40000000, end=0x42FFFFFF)
    def read_payload(uc, access, address, width, value, _):
        reads.append((address - source, width))

    def write_payload(uc, access, address, width, value, _):
        writes.append((address - destination, width))

    cpu.hook_add(UC_HOOK_MEM_READ, read_payload, begin=source-4, end=source+count+4)
    cpu.hook_add(UC_HOOK_MEM_WRITE, write_payload, begin=destination-4, end=destination+130)
    cpu.hook_add(UC_HOOK_CODE, executed)
    stack = cpu.reg_read(UC_ARM_REG_SP)
    cpu.reg_write(UC_ARM_REG_LR, stop | 1)
    if aligned_copy:
        cpu.reg_write(UC_ARM_REG_R0, destination)
        cpu.reg_write(UC_ARM_REG_R1, source)
        cpu.reg_write(UC_ARM_REG_R2, 130)
        cpu.reg_write(UC_ARM_REG_R3, count)
    else:
        cpu.reg_write(UC_ARM_REG_R0, source)
        cpu.reg_write(UC_ARM_REG_R1, count)
    cpu.emu_start(send | 1, stop, count=20000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == stack
    assert events == expected
    assert cpu.mem_read(destination, 130) == payload + b'\xA5' * (130 - count)
    for transactions in (reads, writes):
        copied_offsets = [byte for start, width in transactions for byte in range(start, start+width)]
        assert copied_offsets == list(range(count)), (medium, offset, count, transactions)
    return events, steps, max(width for _, width in writes)


def check_unsigned_ranges(image, target):
    from itertools import product
    from run_goz_f401_tim3 import full
    from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                                   UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP)

    symbols = full.symbols_at(image.with_suffix('.symbols.txt'))
    stop = symbols['PASCALMAIN']
    entry = next(address for name, address in symbols.items()
                 if name.startswith('MIKRODMABUFFERSF401_$$_INRANGE$'))
    cpu, _ = full.adxl.prepare_image(
        image.read_bytes(), target, flash_base=target.flash_base, stop_before=stop)
    stack = cpu.reg_read(UC_ARM_REG_SP)
    ranges = ((target.ram_base, target.ram_base + target.ram_bytes),
              (target.flash_base, target.flash_base + target.flash_bytes),
              (0, 0xFFFFFFFF), (0xFFFFFFFF, 0))
    counts = (0, 1, 2, 4, 130, 0xFFFF, 0x10000, 0x80000000, 0xFFFFFFFF)
    cases = 0
    for start, end in ranges:
        addresses = {value for value in (0, start - 1, start, start + 1, end - 2,
                    end - 1, end, end + 1, 0xFFFFFFFE, 0xFFFFFFFF) if 0 <= value <= 0xFFFFFFFF}
        for address, count in product(sorted(addresses), counts):
            cpu.reg_write(UC_ARM_REG_R0, address)
            cpu.reg_write(UC_ARM_REG_R1, count)
            cpu.reg_write(UC_ARM_REG_R2, start)
            cpu.reg_write(UC_ARM_REG_R3, end)
            cpu.reg_write(UC_ARM_REG_LR, stop | 1)
            cpu.emu_start(entry | 1, stop, count=200)
            assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == stack
            expected = start <= address < end and count <= end - address
            actual = cpu.reg_read(UC_ARM_REG_R0)
            assert actual == expected, (hex(address), count, start, end, actual, expected)
            cases += 1
    return cases


def compare_goz_sends(baseline, candidate, report, *, check_aligned_copy=False):
    profiles = []
    for profile in ('release', 'debug'):
        images = [out / profile / 'MyProject.bin' for out in (baseline, candidate)]
        comparison = []
        for image in images:
            report_data = json.loads((image.parent / 'build-statistics.json').read_bytes())
            assert sha(image) == report_data['sha256']
            comparison.append({'binSha256': report_data['sha256'],
                               'disasmSha256': sha(image.with_suffix('.disasm.txt')),
                               'flashBytes': report_data['memory']['flashUsed']})
        scenarios = []
        for medium in ('SRAM', 'Flash'):
            for offset in range(4):
                for count in (1, 2, 7, 8, 63, 130):
                    before, after = (goz_send_trace(image, count, medium, offset) for image in images)
                    assert relative_buffer_trace(before[0]) == relative_buffer_trace(after[0])
                    scenarios.append({'bytes': count, 'source': medium, 'sourceOffset': offset,
                                      'events': len(after[0]), 'before': before[1], 'after': after[1],
                                      'maxStoreWidth': after[2]})
        aligned = []
        if check_aligned_copy:
            for medium in ('SRAM', 'Flash'):
                _, steps, width = goz_send_trace(images[1], 130, medium, 0, aligned_copy=True)
                assert width == 4
                aligned.append({'bytes': 130, 'source': medium, 'instructions': steps, 'maxStoreWidth': width})
        profiles.append({'profile': profile, 'before': comparison[0], 'after': comparison[1],
                         'scenarios': scenarios, 'alignedCopy': aligned})
        print(profile, len(scenarios), 'send cases,', len(aligned), 'aligned copies')
    report.write_text(json.dumps({'status': 'passed', 'hardwareAccessed': False,
                                  'profiles': profiles}, indent=2)+'\n', encoding='utf-8')


def main():
    global WORK
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=WORK)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--probes-only', action='store_true',
                        help='Run the DMA probes without the archived import attempt')
    parser.add_argument('--compare-goz', type=Path, nargs=2, metavar=('BEFORE', 'AFTER'))
    parser.add_argument('--aligned-copy', action='store_true',
                        help='Also exercise the guarded copy helper with aligned buffers')
    args = parser.parse_args()
    if args.compare_goz:
        return compare_goz_sends(*args.compare_goz, args.report or ROOT/'reports/goz-f401-dma2-buffer-paths.json',
                                 check_aligned_copy=args.aligned_copy)
    WORK = args.output.resolve()
    report_path = args.report or ROOT/'reports/dma-start-validation.json'
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/run_dma_buffers.py',
               ROOT/'tests/run_serial_reads.py', ROOT/'tests/run_record_layout.py', ROOT/'apc.py',
               ROOT/'libraries/stm32/MikroDMABuffersF401.pas', *(ROOT/'compat').glob('*.py')]
    source = config.write(WORK/'inputs'/(NAME+'.mpas'), SOURCE)
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(),
              'inputHashes': {source.relative_to(ROOT).as_posix(): sha(source)}, 'images': [], 'negative': [],
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}}
    try:
        for target in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
            for profile in ('debug', 'release'):
                out = WORK/target/profile
                build = apc.build(source, [], out, profile, target=target, libraries=buffers.LIBRARIES)
                disassembly = out/(NAME+'.disasm.txt')
                assert sha(out/(NAME+'.bin')) == build['sha256']
                assert 'COMPLETESTREAMSETUP' in disassembly.read_text()
                cases = observe_cases(out, TARGETS[target])
                range_cases = check_unsigned_ranges(out/(NAME+'.bin'), TARGETS[target])
                report['images'].append({'target': target, 'profile': profile, 'imageSha256': build['sha256'],
                                         'disasmSha256': sha(disassembly), 'flashBytes': build['flashBytes'],
                                         'staticRamBytes': build['staticRamBytes'], 'scenarios': cases,
                                     'unsignedRangeCases': range_cases})
        negative(report)
        regressions(report, include_project_attempt=not args.probes_only)
        assert all(sha(ROOT/p) == h for p, h in report['inputHashes'].items())
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        report_path.write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'frontend rejections')


if __name__ == '__main__':
    main()
