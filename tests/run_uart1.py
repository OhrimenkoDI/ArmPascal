"""Verify own F401 UART1 against ST baud arithmetic and actual Thumb MMIO."""
from datetime import datetime, timezone
import json
from pathlib import Path
from unittest.mock import patch

import apc
from compat.targets import TARGETS
from emulator_version import engine_info
import investigate_native_uart1 as native
import run_dma_buffers as buffers
import run_dma_config as config
import run_record_layout as layout
import run_serial_reads as serial
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/uart1'
LIBRARY = 'uart1-f401'
NAME = 'Uart1Probe'
RCC_PLL = native.RCC_CFGR-4
PLL_84MHZ = 16 | (336 << 6) | (1 << 16) | (7 << 24)
GPIO, UART = native.GPIOB, native.UART
GPIO_CLOCK = config.alias(native.RCC_AHB1ENR, 1)
UART_CLOCK = config.alias(native.RCC_APB2ENR, 4)
SOURCE = '''program Uart1Probe;
var Results:array[0..1] of DWord;
begin
  UART1_Init_Advanced(250000,_UART_8_BIT_DATA,_UART_NOPARITY,_UART_ONE_STOPBIT,@_GPIO_MODULE_UART1_PB67);
  Results[0]:=81; Results[1]:=$600D0099; while true do;
end.
'''
SEED = {GPIO: 0x280, GPIO+4: 0x1166, GPIO+8: 0x00132050, GPIO+12: 0x0000F010,
        GPIO+0x20: 0xAB765432, native.RCC_AHB1ENR: 8, native.RCC_APB2ENR: 0x100,
        UART+12: 0x20, UART+16: 0x2000, UART+20: 0x300}


def expected(brr, cfgr, pll):
    events = [['read', native.RCC_CFGR, 4, cfgr]]
    if pll is not None:
        events.append(['read', RCC_PLL, 4, pll])
    events.extend([['write', GPIO_CLOCK, 4, 1], ['write', UART_CLOCK, 4, 1], ['dsb'], ['read', UART+12, 4, 0x20]])
    registers = SEED.copy()
    registers[native.RCC_AHB1ENR] |= 2
    registers[native.RCC_APB2ENR] |= 16
    for offset, mask, value in ((4, 0xC0, 0), (8, 0xF000, 0xA000), (12, 0xF000, 0),
                                (32, 0xFF000000, 0x77000000), (0, 0xF000, 0xA000)):
        address = GPIO+offset
        old = registers[address]
        new = (old & ~mask) | value
        registers[address] = new
        events.extend([['read', address, 4, old], ['write', address, 4, new]])
    for address, value in ((UART+12, 0), (UART+16, 0), (UART+20, 0), (UART+8, brr), (UART+12, 0x200C)):
        registers[address] = value
        events.append(['write', address, 4, value])
    return events, {f'{address:08X}': registers[address] for address in native.OBSERVED}


def images(report):
    source = config.write(WORK/'inputs'/(NAME+'.mpas'), SOURCE)
    report['inputHashes'][source.relative_to(ROOT).as_posix()] = sha(source)
    cases = [('hsi', 0x0, None, 64), ('apb2-div2', 0x8000, None, 32), ('ahb-div2', 0x80, None, 32),
             ('both-div2', 0x8080, None, 16), ('pll-hsi', 0x8, PLL_84MHZ, 336),
             ('pll-hsi-ahb-div2-apb2-div2', 0x8088, PLL_84MHZ, 84)]
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        target = TARGETS[name]
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            result = apc.build(source, [], out, profile, target=name, libraries=[LIBRARY])
            assert sha(out/(NAME+'.bin')) == result['sha256']
            symbols = {p[2]: int(p[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines() if len(p:=line.split()) == 3}
            barrier = symbols['MIKROUART1F401_$$_COMPLETECLOCKENABLE']
            measured = []
            for case, cfgr, pll, brr in cases:
                seed = {**SEED, native.RCC_CFGR: cfgr}
                if pll is not None:
                    seed[RCC_PLL] = pll

                def run():
                    return layout.observe(out, NAME, 1, config.MARKER, target)

                (values, stats), trace, state, _ = native.trace_uart(run, layout, seed, barrier=barrier)
                wanted_trace, wanted_state = expected(brr, cfgr, pll)
                assert values == [81] and trace == wanted_trace and state == wanted_state, (case, values, trace, wanted_trace, state)
                measured.append({'case': case, 'expectedBrr': brr, 'trace': trace, 'registers': state, 'execution': stats})
            failures = [
                ('hse', [('read', native.RCC_CFGR, 4, 4)]),
                ('hse-pll', [('read', native.RCC_CFGR, 4, 8), ('read', RCC_PLL, 4, PLL_84MHZ | (1 << 22))]),
                ('zero-pllm', [('read', native.RCC_CFGR, 4, 8), ('read', RCC_PLL, 4, PLL_84MHZ & ~63)]),
                ('out-of-range-brr', [('read', native.RCC_CFGR, 4, 0xF0)]),
                ('uart-already-enabled', [('read', native.RCC_CFGR, 4, 0), ('write', GPIO_CLOCK, 4, 1),
                                          ('write', UART_CLOCK, 4, 1), ('dsb',), ('read', UART+12, 4, 0x200C)]),
            ]
            for failure, events in failures:
                config.observe(out, target, events, halt=True, image_name=NAME)
                measured.append({'case': failure, 'trace': events, 'halted': True})
            report['images'].append({'target': name, 'profile': profile, 'imageSha256': result['sha256'],
                                     'disasmSha256': sha(out/(NAME+'.disasm.txt')), 'staticRamBytes': result['staticRamBytes'],
                                     'flashBytes': result['flashBytes'], 'scenarios': measured})
            print(name, profile, len(measured), 'UART scenarios', flush=True)


def project_attempt(report):
    with patch.object(serial, 'WORK', WORK/'project-attempt'):
        serial.project_attempt(report, extra_libraries=[config.LIBRARY, buffers.LIBRARY, LIBRARY],
                               expected=(None, 11, 'Identifier not found "GPIO_Alternate_Function_Enable"'))
    diagnostic = report['projectAttempt']['diagnostic']
    assert 'uTim1Ext.mpas(11,3)' in diagnostic and 'uUSART1DMA2p401.mpas' not in diagnostic


def rounding_probe(report):
    name = 'UartRoundProbe'
    source = config.write(WORK/'inputs'/(name+'.mpas'), SOURCE.replace(NAME, name).replace('250000', '251000'))
    report['inputHashes'][source.relative_to(ROOT).as_posix()] = sha(source)
    target = TARGETS['STM32F401RC']
    report['roundingCarry'] = []
    for profile in ('debug', 'release'):
        out = WORK/'rounding'/profile
        built = apc.build(source, [], out, profile, target=target.name, libraries=[LIBRARY])
        table = (out/(name+'.symbols.txt')).read_text().splitlines()
        barrier = next(int(p[0], 16) for line in table if len(p:=line.split()) == 3 and p[2].endswith('_$$_COMPLETECLOCKENABLE'))

        def run():
            return layout.observe(out, name, 1, config.MARKER, target)

        (values, stats), trace, state, _ = native.trace_uart(run, layout, {**SEED, native.RCC_CFGR: 0}, barrier=barrier)
        wanted_trace, wanted_state = expected(64, 0, None)
        assert values == [81] and trace == wanted_trace and state == wanted_state
        assert sha(out/(name+'.bin')) == built['sha256']
        report['roundingCarry'].append({'profile': profile, 'brr': state[f'{UART+8:08X}'], 'trace': trace,
                                        'imageSha256': built['sha256'], 'disasmSha256': sha(out/(name+'.disasm.txt')),
                                        'execution': stats})


def main():
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/run_record_layout.py',
               ROOT/'tests/investigate_native_uart1.py', ROOT/'tests/run_serial_reads.py', ROOT/'apc.py',
               ROOT/'libraries/stm32/MikroUART1F401.pas', *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(), 'inputHashes': {},
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}, 'images': [],
              'nativeReportSha256': sha(ROOT/'reports/native-uart1.json')}
    try:
        images(report)
        rounding_probe(report)
        project_attempt(report)
        assert all(sha(ROOT/p) == h for p, h in report['inputHashes'].items())
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/uart1-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
