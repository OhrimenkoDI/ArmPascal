"""Verify the I2C1 startup writes of F401 Thumb images on a modeled bus."""

from datetime import datetime, timezone
import json
from pathlib import Path

import apc
from compat.targets import TARGETS
from emulator_version import engine_info
import run_dma_config as config
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/i2c1-f401'
REPORT = ROOT/'reports/i2c1-f401-validation.json'
LIBRARY = 'i2c1-f401'
NAME = 'I2C1Probe'
RCC_CFGR, RCC_PLL = 0x40023808, 0x40023804
GPIO, I2C = 0x40020400, 0x40005400
GATES = [('write', config.alias(0x40023830, 1), 4, 1),
         ('write', config.alias(0x40023840, 21), 4, 1), ('dsb',)]


def build(folder, target, profile, *, speed=100000, module='@_GPIO_MODULE_I2C1_PB89', hse=False):
    setup = 'APCSetF401HseFrequency(25000000);' if hse else ''
    source = config.write(folder/'inputs'/f'{NAME}.mpas', f'''program {NAME};
var Results: array[0..1] of DWord;
begin
  {setup}
  I2C1_Init_Advanced({speed}, {module});
  Results[0]:=42;
  Results[1]:=$600D0099; while true do;
end.
''')
    out = folder/profile
    meta = apc.build(source, [], out, profile, target=target, libraries=[LIBRARY])
    assert sha(out/f'{NAME}.bin') == meta['sha256']
    return out, {'target': target, 'profile': profile, 'sourceSha256': sha(source), 'binSha256': meta['sha256'],
                 'disasmSha256': sha(out/f'{NAME}.disasm.txt'), 'checks': []}


def clock_reads(cfgr, pll=None):
    events = [('read', RCC_CFGR, 4, cfgr)]
    if pll is not None:
        events.append(('read', RCC_PLL, 4, pll))
    return events


def init_writes(frequency, ccr, trise):
    events = [*GATES, ('read', I2C, 4, 0)]
    gpio_values = [
        (0x04, 0x0000A050, 0x0000A350),
        (0x08, 0xA5AF55FF, 0xA5A555FF),
        (0x0C, 0x550F5500, 0x55005500),
        (0x24, 0xABCDEF13, 0xABCDEF44),
        (0, 0xA5A055FF, 0xA5AA55FF),
    ]
    for offset, old, new in gpio_values:
        events.extend([('read', GPIO+offset, 4, old), ('write', GPIO+offset, 4, new)])
    registers = [(0, 0), (4, frequency), (8, 0x4000), (12, 0), (0x1C, ccr),
                 (0x20, trise), (0x24, 0), (0, 1)]
    events.extend(('write', I2C+offset, 4, value) for offset, value in registers)
    return events


def check(image, out, case, events, *, halt=False):
    result = config.observe(out, TARGETS[image['target']], events, halt=halt, image_name=NAME)
    if halt:
        assert result is None
    else:
        values, execution = result
        assert values == [42], (case, values)
    image['checks'].append({'case': case, 'halted': halt, 'mmio': events,
                            **({} if halt else {'execution': execution})})


def main():
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'compat/libraries.py',
               ROOT/'libraries/stm32/MikroI2C1F401.pas', ROOT/'libraries/stm32/MikroClockF401.pas']
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(),
              'hardwareAccessed': False, 'emulator': engine_info(), 'images': [],
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
              'sourceHashes': {path.relative_to(ROOT).as_posix(): sha(path) for path in tracked}}
    try:
        for target in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
            for profile in ('debug', 'release'):
                out, image = build(WORK/target, target, profile)
                for case, cfgr, pll, apb, ccr, trise in (
                    ('hsi-reset', 0x0000, None, 16, 80, 17),
                    ('apb1-and-ahb-divided', 0x9080, None, 4, 20, 5),
                    ('pll-apb1-divided', 0x1008, 0x07015410, 42, 210, 43),
                ):
                    check(image, out, case, [*clock_reads(cfgr, pll), *init_writes(apb, ccr, trise)])
                for case, cfgr, pll in (
                    ('unknown-hse', 4, None),
                    ('apb1-below-minimum', 0x1C80, None),
                    ('apb1-overclocked', 8, 0x07015410),
                    ('fractional-mhz', 0x1488, 0x07015410),
                ):
                    check(image, out, case, clock_reads(cfgr, pll), halt=True)
                check(image, out, 'already-enabled', [*clock_reads(0), *GATES, ('read', I2C, 4, 1)], halt=True)
                report['images'].append(image)

        for profile in ('debug', 'release'):
            out, image = build(WORK/'hse-known', 'STM32F401RC', profile, hse=True)
            check(image, out, 'hse-pll', [*clock_reads(0x100A, 0x27415419), *init_writes(42, 210, 43)])
            report['images'].append(image)
        for case, args in [('wrong-pins', {'module': 'nil'}), ('fast-mode', {'speed': 400000})]:
            out, image = build(WORK/case, 'STM32F401RC', 'debug', **args)
            check(image, out, case, [], halt=True)
            report['images'].append(image)
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=repr(exc))
        raise
    finally:
        REPORT.write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'I2C1 images passed,', sum(len(x['checks']) for x in report['images']), 'scenarios')


if __name__ == '__main__':
    main()
