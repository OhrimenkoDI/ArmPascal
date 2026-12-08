"""Verify F401 DMA2 USART1 start against ordered ARM MMIO and DSB evidence."""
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


def regressions(report):
    baseline = ROOT/'reports/dma-buffers-validation.json'
    old = json.loads(baseline.read_bytes())
    current = {'images': [], 'inputHashes': {}}
    with patch.object(buffers, 'WORK', WORK/'buffer-regressions'):
        buffers.positive(current)
    assert old['images'] == json.loads(json.dumps(current['images']))
    report['bufferRegression'] = {'baselineSha256': sha(baseline), 'unchangedImages': len(current['images']),
                                  'scenariosRepeated': sum(len(row['scenarios']) for row in current['images'])}
    with patch.object(serial, 'WORK', WORK/'project-attempt'):
        serial.project_attempt(report, extra_libraries=[config.LIBRARY, buffers.LIBRARY],
                               expected=(None, 108, 'Identifier not found "UART1_Init_Advanced"'))


def main():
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
                report['images'].append({'target': target, 'profile': profile, 'imageSha256': build['sha256'],
                                         'disasmSha256': sha(disassembly), 'flashBytes': build['flashBytes'],
                                         'staticRamBytes': build['staticRamBytes'], 'scenarios': cases})
        negative(report)
        regressions(report)
        assert all(sha(ROOT/p) == h for p, h in report['inputHashes'].items())
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/dma-start-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'frontend rejections')


if __name__ == '__main__':
    main()
