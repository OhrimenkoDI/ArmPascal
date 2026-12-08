"""Verify RCC-derived DWT delay and the next diagnostics in GozStend."""

from datetime import datetime, timezone
import json
from pathlib import Path
from unittest.mock import patch

import apc
from compat.targets import TARGETS
from emulator_version import engine_info
import run_dma_config as config
import run_serial_reads as serial
from run_systick_legacy import sha
from run_unit_formal_names import LIBS
import run_uart1 as uart


ROOT = apc.ROOT
WORK = ROOT/'build/delay-f401'
LIBRARY = 'delay-f401'
NAME = 'DelayF401Probe'
DEMCR, CTRL, COUNT = 0xE000EDFC, 0xE0001000, 0xE0001004
RCC_CFGR, RCC_PLL = 0x40023808, 0x40023804
PLL_84MHZ = 16 | (336 << 6) | (1 << 16) | (7 << 24)


def counts(*samples):
    return [('read', COUNT, 4, value & 0xFFFFFFFF) for value in samples]


def scenarios():
    hsi = [('read', RCC_CFGR, 4, 0)]
    enable = [('read', DEMCR, 4, 0x100), ('write', DEMCR, 4, 0x01000100), ('dsb',),
              ('read', CTRL, 4, 0x1000), ('write', CTRL, 4, 0x1001), ('dsb',)]
    active = [('read', DEMCR, 4, 0x01000100), ('read', CTRL, 4, 0x1001)]
    return [
        ('hsi', [*hsi, *enable, *counts(100, 16099, 16100, 16101)], False),
        ('ahb-divided-wrap-and-ppre2-ignored', [('read', RCC_CFGR, 4, 0xE080), *active,
                                               *counts(0xFFFFF800, 0xFFFFF800, 0xFFFFF800+8000, 0xFFFFF800+8001)], False),
        ('pll-84-mhz', [('read', RCC_CFGR, 4, 8), ('read', RCC_PLL, 4, PLL_84MHZ), *active,
                        *counts(11, 84010, 84011, 84012)], False),
        ('hse', [('read', RCC_CFGR, 4, 4)], True),
        ('pll-hse', [('read', RCC_CFGR, 4, 8), ('read', RCC_PLL, 4, PLL_84MHZ | (1 << 22))], True),
        ('no-cycle-counter', [*hsi, ('read', DEMCR, 4, 0x01000000), ('read', CTRL, 4, 0x02000000)], True),
        ('stalled-after-progress', [*hsi, *active, *counts(7, 100, *([100]*32))], True),
    ]


def main():
    source = config.write(WORK/'inputs'/(NAME+'.mpas'), f'''program {NAME};
var Results: array[0..1] of DWord;
begin
  Delay_1ms();
  Results[0]:=42;
  Results[1]:=$600D0099; while true do;
end.
''')
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/run_uart1.py',
               ROOT/'tests/run_serial_reads.py', ROOT/'apc.py', ROOT/'compat/libraries.py',
               *(ROOT/'libraries/stm32'/name for name in ('MikroClockF401.pas', 'MikroDelayF401.pas', 'MikroUART1F401.pas'))]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(),
              'inputHashes': {source.relative_to(ROOT).as_posix(): sha(source)}, 'images': [],
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}}
    try:
        cases = scenarios()
        report['expectedTraces'] = {name: events for name, events, _ in cases}
        for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
            for profile in ('debug', 'release'):
                out = WORK/name/profile
                build = apc.build(source, [], out, profile, target=name, libraries=[LIBRARY])
                assert sha(out/(NAME+'.bin')) == build['sha256']
                checks = []
                for case, events, halt in cases:
                    result = config.observe(out, TARGETS[name], events, image_name=NAME, halt=halt)
                    if halt:
                        assert result is None
                        checks.append({'case': case, 'halted': True})
                    else:
                        values, execution = result
                        assert values == [42]
                        checks.append({'case': case, 'execution': execution})
                report['images'].append({'target': name, 'profile': profile, 'imageSha256': build['sha256'],
                                         'disasmSha256': sha(out/(NAME+'.disasm.txt')), 'staticRamBytes': build['staticRamBytes'],
                                         'flashBytes': build['flashBytes'], 'checks': checks})
        uart_report = {'inputHashes': {}, 'images': []}
        with patch.object(uart, 'WORK', WORK/'uart-regression'):
            uart.images(uart_report)
            uart.rounding_probe(uart_report)
        report['uartRegression'] = uart_report
        with patch.object(serial, 'WORK', WORK/'project-attempt'):
            serial.project_attempt(report, extra_libraries=[*LIBS, 'timer-tick-f401', LIBRARY],
                                   expected=(None, 262, 'Identifier not found "GPIO_Config"'))
        assert 'uADXL345Soft.mpas(262,3)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/delay-f401-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'delay images passed,', len(uart_report['images']), 'UART regression images passed')


if __name__ == '__main__':
    main()
