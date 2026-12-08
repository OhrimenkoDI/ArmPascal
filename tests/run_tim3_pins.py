"""Compare TIM3 pin routing with native code and verify the owned ARM MMIO order."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError
from compat.project import read_source
from compat.targets import TARGETS
from compat.tim3_pins import LIBRARY
import compare_targets as native
from emulator_version import engine_info
import investigate_native_uart1 as bus
import run_dma_config as config
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/tim3-pins'
NAME = 'TIM3PinProbe'
LEGACY = ROOT/'legacy-snapshots/autonomy-20261206/GozStend/uTim3DMA401.mpas'
LISTING = ROOT/'legacy-snapshots/listings-20261207/GozStend/F401.lst'
RCC_AHB1ENR, RCC_APB1ENR = 0x40023830, 0x40023840
PINS = [(0x40020000, 0, 6), (0x40020000, 0, 7), (0x40020400, 1, 0)]
GPIO_FIELDS = (0, 4, 8, 12, 32)
SEEDS = (0, 0x55555555, 0xAAAAAAAA)


def build_input():
    raw, _ = read_source(LEGACY)
    body = '\n'.join(line.split('//', 1)[0].strip() for line in raw.splitlines()[180:185])
    assert body.count('GPIO_Alternate_Function_Enable') == 3 and 'RCC_APB1ENR.TIM3EN := 1' in body
    source = f'''program {NAME};
var Results:array[0..1] of DWord;
begin
  {body}
  Results[0]:=$1234; Results[1]:=$600D0099; while true do;
end.
'''
    return config.write(WORK/'inputs'/(NAME+'.mpas'), source)


def initial_state(seed):
    return {base+field: seed for base, _, _ in PINS for field in GPIO_FIELDS}


def reference(seed):
    state = initial_state(seed)
    events = [('write', config.alias(RCC_APB1ENR, 1), 4, 1), ('dsb',)]
    for base, bank, pin in PINS:
        events.extend([('write', config.alias(RCC_AHB1ENR, bank), 4, 1), ('dsb',)])
        fields = [(4, pin, 1, 0), (8, pin*2, 3, 2), (12, pin*2, 3, 0), (32, pin*4, 15, 2), (0, pin*2, 3, 2)]
        for offset, shift, mask, value in fields:
            address = base+offset
            old = state[address]
            new = (old & ~(mask << shift)) | (value << shift)
            events.extend([('read', address, 4, old), ('write', address, 4, new)])
            state[address] = new
    return events, state


def native_check(report, source):
    target = TARGETS['STM32F401RC']
    native.WORK = WORK/'native'
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, [])
    gnu = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    image = out/(NAME+'.bin')
    dump = out/(NAME+'.disasm.txt')
    command = [str(gnu/'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-marm', '-Mforce-thumb', str(image)]
    dump.write_bytes(subprocess.check_output(command, cwd=out))

    def run():
        return native_execution.native_values(out, built, target, compiler, NAME, 1, config.MARKER)

    comparisons = []
    for seed in SEEDS:
        values, trace, _, _ = bus.trace_uart(run, native_execution, initial_state(seed))
        assert values == [0x1234]
        assert trace[0] == ['write', config.alias(RCC_APB1ENR, 1), 4, 1]
        actual = initial_state(seed)
        ports = {base: [] for base, _, _ in PINS}
        for operation, address, width, value in trace[1:]:
            assert address == RCC_AHB1ENR or address in actual
            assert width == 4
            if operation == 'write' and address in actual:
                actual[address] = value
                ports[address & ~0x3FF].append(address)
        assert actual == reference(seed)[1]
        for base, addresses in ports.items():
            assert addresses[0] == base and addresses[-1] == base+32, addresses
        comparisons.append({'seed': seed, 'trace': trace, 'modeBeforeAlternateField': True})
    manifest = json.loads((LISTING.parents[1]/'manifest.json').read_bytes())['files']
    entry, = [file for file in manifest if ROOT/file['snapshot'] == LISTING]
    assert sha(LISTING) == entry['sha256']
    listing = LISTING.read_text(encoding='cp1251')
    loaded = re.search(r'0x[\dA-F]+\s+0x([\dA-F]{8})\s+RCC_APB1ENR\+0', listing)[1]
    assert int(loaded[4:]+loaded[:4], 16) == config.alias(RCC_APB1ENR, 1)
    report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': built['command'], 'disassembler': command,
                        'binSha256': sha(image), 'listingSha256': sha(out/(NAME+'.lst')), 'disasmSha256': sha(dump),
                        'comparisons': comparisons}


def arm_check(report, source):
    cases = {seed: reference(seed)[0] for seed in SEEDS}
    report['expectedTracesBySeed'] = cases
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            built = apc.build(source, [], out, profile, target=name, libraries=[LIBRARY])
            assert sha(out/(NAME+'.bin')) == built['sha256']
            checks = []
            for seed, events in cases.items():
                values, result = config.observe(out, TARGETS[name], events, image_name=NAME)
                assert values == [0x1234]
                checks.append({'seed': seed, 'values': values, 'execution': result})
            report['images'].append({'target': name, 'profile': profile, 'imageSha256': built['sha256'],
                                     'disasmSha256': sha(out/(NAME+'.disasm.txt')), 'staticRamBytes': built['staticRamBytes'],
                                     'flashBytes': built['flashBytes'], 'scenarios': checks})


def negative(report):
    for name, body in [('clock-disable', 'RCC_APB1ENR.TIM3EN:=0;'), ('clock-write', 'RCC_APB1ENR:=1;'),
                       ('descriptor-address', 'X:=DWord(@_GPIO_MODULE_TIM3_CH1_PA6);'),
                       ('indirect-config', 'GPIO_Alternate_Function_Enable(_GPIO_MODULE_TIM3_CH1_PA6);')]:
        path = config.write(WORK/'negative'/f'{name}.mpas', f'program Negative;var X:DWord;begin {body} end.\n')
        try:
            apc.build(path, [], WORK/'negative-out'/name, 'debug', target='STM32F401RC', libraries=[LIBRARY])
        except CompatibilityError as exc:
            assert exc.code == 'MP034', str(exc)
            report['negative'].append({'case': name, 'diagnostic': str(exc)})
        else:
            raise AssertionError(name)


def main():
    source = build_input()
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/investigate_native_uart1.py',
               ROOT/'tests/run_serial_reads.py', ROOT/'apc.py', ROOT/'libraries/stm32/MikroTIM3PinsF401.pas',
               *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(),
              'inputHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in (source, LEGACY, LISTING)},
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}, 'images': [], 'negative': []}
    try:
        native_check(report, source)
        arm_check(report, source)
        negative(report)
        with patch.object(serial, 'WORK', WORK/'project-attempt'):
            serial.project_attempt(report, extra_libraries=[config.LIBRARY, 'dma-buffers-f401', 'uart1-f401',
                                   'timer-input-f401', 'dma1-flags-f401', LIBRARY],
                                   expected=(None, 191, 'Identifier not found "TIM3_CR1"'))
        assert 'uTim3DMA401.mpas(191,3)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/tim3-pins-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'frontend rejections')


if __name__ == '__main__':
    main()
