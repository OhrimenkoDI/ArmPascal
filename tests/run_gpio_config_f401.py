"""Verify native GPIO_Config flags and owned F401 MMIO on the ADXL345 soft-I2C case."""

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import apc
from compat.targets import TARGETS
import compare_targets as native
from emulator_version import engine_info
import investigate_native_uart1 as bus
import run_dma_config as config
import run_gpio_library as digital
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha
from run_unit_formal_names import LIBS


ROOT = apc.ROOT
WORK = ROOT/'build/gpio-config'
NAME = 'GPIOConfigF401Probe'
RCC = 0x40023830
PORTS = (0x40020000, 0x40020400, 0x40020800)
SEED = {RCC: 0x08, **{base+offset: 0x55555555 for base in PORTS for offset in range(0, 40, 4)}}
CALLS = '''GPIO_Config(@GPIOA_BASE, _GPIO_PINMASK_4 or _GPIO_PINMASK_5,
              _GPIO_CFG_MODE_OUTPUT or _GPIO_CFG_SPEED_MAX or _GPIO_CFG_OTYPE_OD or _GPIO_CFG_PULL_UP);
GPIO_Config(@GPIOB_BASE, $8010,
              _GPIO_CFG_MODE_OUTPUT or _GPIO_CFG_SPEED_FAST or _GPIO_CFG_OTYPE_PP or _GPIO_CFG_PULL_DOWN);
GPIO_Config(@GPIOC_BASE, $810, _GPIO_CFG_MODE_INPUT or _GPIO_CFG_PULL_UP);
GPIO_Config(@GPIOA_BASE, $400, _GPIO_CFG_MODE_OUTPUT or _GPIO_CFG_OTYPE_OD or _GPIO_CFG_PULL_NO);'''
CASES = ((0, 0x30, 1, 1, 3, 1), (1, 0x8010, 1, 0, 2, 2), (2, 0x810, 0, 0, 0, 1), (0, 0x400, 1, 1, 0, 0))


def program(body):
    return f'''program {NAME};
var Results: array[0..1] of DWord;
begin
  {body}
  Results[0]:=42;
  Results[1]:=$600D0099; while true do;
end.
'''


def expected():
    final = SEED.copy()
    events = []

    def field(address, offset, mask, value):
        prior = final[address]
        updated = (prior & ~(mask << offset)) | (value << offset)
        events.extend([('read', address, 4, prior), ('write', address, 4, updated)])
        final[address] = updated

    for bank, mask, mode, drive, speed, pull in CASES:
        base = PORTS[bank]
        field(RCC, bank, 1, 1)
        events.append(('read', RCC, 4, final[RCC]))
        for pin in range(16):
            if mask & (1 << pin):
                if mode:
                    field(base+8, 2*pin, 3, speed)
                    field(base+4, pin, 1, drive)
                field(base+12, 2*pin, 3, pull)
                field(base, 2*pin, 3, mode)
    return events, final


def native_check(report, source, expected_final):
    target = TARGETS['STM32F401RC']
    native.WORK = WORK/'native'
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, [])
    image = out/(NAME+'.bin')
    dump = out/(NAME+'.disasm.txt')
    gnu = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    command = [str(gnu/'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-marm', '-Mforce-thumb', str(image)]
    dump.write_bytes(subprocess.check_output(command, cwd=out))

    def run():
        return native_execution.native_values(out, built, target, compiler, NAME, 1, config.MARKER)

    values, trace, _, _ = bus.trace_uart(run, native_execution, SEED)
    registers = SEED.copy()
    for operation, address, width, value in trace:
        assert address in registers and width == 4, (operation, f'{address:08X}', width)
        if operation == 'write':
            registers[address] = value
    assert values == [42] and registers == expected_final, (values, registers, expected_final)
    report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': built['command'], 'disassembler': command,
                        'binSha256': sha(image), 'listingSha256': sha(out/(NAME+'.lst')), 'disasmSha256': sha(dump),
                        'trace': trace}


def main():
    source = config.write(WORK/'inputs'/(NAME+'.mpas'), program(CALLS))
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/run_gpio_library.py',
               ROOT/'tests/investigate_native_uart1.py', ROOT/'compat/libraries.py', ROOT/'libraries/stm32/MikroGPIOF401.pas']
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(), 'images': [],
              'inputHashes': {source.relative_to(ROOT).as_posix(): sha(source)},
              'sourceHashes': {path.relative_to(ROOT).as_posix(): sha(path) for path in tracked}}
    try:
        events, final = expected()
        native_check(report, source, final)
        report['expectedTrace'] = events
        report['digitalRegression'] = []
        direct = digital.source().replace('program NativeGPIOProbe;', 'program OwnGPIOProbe;{$mode objfpc}{$H-}{$R-}{$Q-} uses MikroGPIOF401;', 1)
        for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
            target = TARGETS[name]
            for profile in ('debug', 'release'):
                out = WORK/name/profile
                build = apc.build(source, [], out, profile, target=name, libraries=['gpio-f401'])
                values, execution = config.observe(out, target, events, image_name=NAME)
                assert values == [42] and sha(out/(NAME+'.bin')) == build['sha256']
                report['images'].append({'target': name, 'profile': profile, 'imageSha256': build['sha256'],
                                         'disasmSha256': sha(out/(NAME+'.disasm.txt')), 'staticRamBytes': build['staticRamBytes'],
                                         'flashBytes': build['flashBytes'], 'execution': execution})
                with patch.object(digital, 'WORK', WORK/'digital-regression'):
                    out, build = digital.compile_fpc(direct, target, profile, 'positive')
                    observed = digital.observe(out, build, target, None, fpc=True)
                assert not observed['knownNativeDeviations']
                report['digitalRegression'].append({'target': name, 'profile': profile, 'cases': len(digital.CASES),
                                                     'imageSha256': build['sha256']})
        report['negative'] = []
        for case, options in [('combined-modes', '$36'), ('combined-pull', '$C4 or $10'),
                              ('combined-speed', '$A14'), ('missing-drive', '$84'), ('alternate', '$08')]:
            path = config.write(WORK/'negative'/case/(NAME+'.mpas'), program(f'GPIO_Config(@GPIOA_BASE,1,{options});'))
            out = WORK/'negative-out'/case
            build = apc.build(path, [], out, 'debug', target='STM32F401RC', libraries=['gpio-f401'])
            config.observe(out, TARGETS['STM32F401RC'], [], image_name=NAME, halt=True)
            report['negative'].append({'case': case, 'imageSha256': build['sha256'], 'haltedBeforeMmio': True})
        with patch.object(serial, 'WORK', WORK/'project-attempt'):
            serial.project_attempt(report, extra_libraries=[*LIBS, 'timer-tick-f401', 'delay-f401'],
                                   expected=(None, 283, 'Argument cannot be assigned to'))
        assert 'uADXL345Soft.mpas(283,9)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/gpio-config-f401-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'GPIO config and', len(report['digitalRegression']), 'digital regression images passed')


if __name__ == '__main__':
    main()
