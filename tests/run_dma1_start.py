"""Verify stopped-timer validation, DMA1 arming and the first GozStend build error."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError
from compat.targets import TARGETS
from compat.dma1_start import LIBRARY
import compare_targets as native
from emulator_version import engine_info
import investigate_native_uart1 as bus
import run_dma1_buffers as buffers
import run_dma_config as config
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/dma1-start'
NAME = 'DMA1StartProbe'
LIBS = [*buffers.LIBS, 'tim3-registers-f401', LIBRARY]
STM = (4, 5, 7, 2)
RCC = config.alias(0x40023830, 21)
CTRL = [0x40026010+0x18*stream for stream in STM]
TIM3 = 0x40000400
MASK = 0x1E00
REQUESTS = MASK | 0x1E
COUNT = 75
CR = (5 << 25) | (1 << 13) | (1 << 11) | (1 << 10) | (1 << 8) | (1 << 6)
BLOCK = '\n'.join(f'DMA1_S{stream}M0AR:=@AR{i}[0]; DMA1_S{stream}NDTR:=75;' for i, stream in enumerate(STM, 1))
ENABLE = '\n'.join(f'EN_DMA1_S{stream}CR_bit:=1;' for stream in STM)
DECL = 'type Halfwords=array[0..74] of Word; var AR1,AR2,AR3,AR4:Halfwords; Results:array[0..4] of DWord;'


def build_input():
    result = '\n'.join(f'Results[{i-1}]:=DWord(@AR{i}[0]);' for i in range(1, 5))
    source = f'''program {NAME};
{DECL}
begin
  DMA1EN_bit:=1;
  {BLOCK}
  CEN_TIM3_CR1_bit:=1;
  HTIE_DMA1_S4CR_bit:=1;
  {ENABLE}
  CEN_TIM3_CR1_bit:=0;
  {result}
  Results[4]:=$600D0099; while true do;
end.
'''
    return config.write(WORK/'inputs'/(NAME+'.mpas'), source)


def legacy_check(report, source):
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
        return native_execution.native_values(out, built, target, compiler, NAME, 4, config.MARKER)

    values, actual, _, _ = bus.trace_uart(run, native_execution, {})
    buffers.validate_addresses(target, values)
    expected = [('write', RCC, 4, 1)]
    for control, address in zip(CTRL, values):
        expected.extend([('write', control+12, 4, address), ('write', control+4, 4, COUNT)])
    expected.extend([('write', config.alias(TIM3, 0), 4, 1), ('write', config.alias(CTRL[0], 3), 4, 1)])
    expected.extend(('write', config.alias(control, 0), 4, 1) for control in CTRL)
    expected.append(('write', config.alias(TIM3, 0), 4, 0))
    assert [tuple(row) for row in actual] == expected
    report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': built['command'], 'disassembler': command,
                        'binSha256': sha(image), 'listingSha256': sha(out/(NAME+'.lst')), 'disasmSha256': sha(dump),
                        'trace': actual}


def trace(addresses, fault=None):
    setup = [('write', RCC, 4, 1), ('dsb',)]
    for control, address in zip(CTRL, addresses):
        setup.extend([('read', control, 4, CR), ('write', control+12, 4, address), ('write', control+4, 4, COUNT)])
    setup.extend([('read', CTRL[0], 4, CR), ('write', config.alias(CTRL[0], 3), 4, 1)])
    checks = [(TIM3, 0x84), (TIM3+4, 8), (TIM3+12, REQUESTS)]
    for i, (control, address) in enumerate(zip(CTRL, addresses)):
        checks.extend([(control, CR | (8 if i == 0 else 0)), (control+20, 0x20),
                       (control+8, TIM3+0x34+4*i), (control+12, address)])
    checks.extend([(0x40026000, 0x00300001), (0x40026004, 0x0C000030)])
    if fault:
        pos, value = fault
        setup.extend(('read', address, 4, expected) for address, expected in checks[:pos])
        return [*setup, ('read', checks[pos][0], 4, value)]
    setup.extend(('read', address, 4, value) for address, value in checks)
    setup.append(('write', TIM3+12, 4, REQUESTS & ~MASK))
    setup.extend(('write', control+4, 4, COUNT) for control in CTRL)
    setup.extend([('write', 0x40026008, 4, 0x003D0000), ('write', 0x4002600C, 4, 0x0F400F7D), ('dsb',)])
    setup.extend(('write', config.alias(control, 0), 4, 1) for control in CTRL)
    return [*setup, ('dsb',), ('write', TIM3+12, 4, REQUESTS), ('dsb',),
            ('write', config.alias(TIM3, 0), 4, 1), ('write', config.alias(TIM3, 0), 4, 0)]


def arm_check(report, source):
    cases = [('start', None), ('timer-already-running', (0, 0x85)), ('wrong-trigger', (1, 0)),
             ('missing-dma-request', (2, REQUESTS & ~0x200)), ('stream-active', (3, CR | 9)),
             ('fifo-enabled', (4, 0x24)), ('wrong-target', (5, TIM3+0x38)), ('wrong-buffer', (6, 0x20000000)),
             ('stream4-missing-half-transfer', (3, CR)), ('late-stream-active', (15, CR | 1)),
             ('low-stream-error', (19, 0x10000)), ('high-stream-error', (20, 0x00800000 | 0x01000000))]
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            built = apc.build(source, [], out, profile, target=name, libraries=LIBS)
            assert sha(out/(NAME+'.bin')) == built['sha256']
            target = TARGETS[name]
            symbols = {p[2]: int(p[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines() if len(p:=line.split()) == 3}
            addresses = [next(value for symbol, value in symbols.items() if symbol.endswith(f'_$$_AR{i}'))
                         for i in range(1, 5)]
            buffers.validate_addresses(target, addresses)
            checks = []
            for label, fault in cases:
                events = trace(addresses, fault)
                observed = config.observe(out, target, events, image_name=NAME, result_count=4, halt=(fault is not None))
                if fault:
                    assert observed is None
                    checks.append({'case': label, 'haltedBeforeAnyStreamEnabled': True})
                else:
                    values, stats = observed
                    assert values == addresses
                    checks.append({'case': label, 'trace': events, 'values': values, 'execution': stats})
            report['images'].append({'target': name, 'profile': profile, 'imageSha256': built['sha256'],
                                     'disasmSha256': sha(out/(NAME+'.disasm.txt')), 'staticRamBytes': built['staticRamBytes'],
                                     'flashBytes': built['flashBytes'], 'checks': checks})


def negative(report):
    starters = ('CEN_TIM3_CR1_bit:=1;', ENABLE)
    variants = [
        ('partial-group', f'{BLOCK} {starters[0]} EN_DMA1_S4CR_bit:=1;'),
        ('missing-counter-start', f'{BLOCK} {starters[1]}'),
        ('missing-buffers', f'{starters[0]} {starters[1]}'),
        ('different-counts', f"{BLOCK.replace('DMA1_S4NDTR:=75', 'DMA1_S4NDTR:=74')} {starters[0]} {starters[1]}"),
        ('reordered-streams', f"{BLOCK} {starters[0]} {ENABLE.replace('S4', 'S2', 1)}"),
    ]
    for name, body in variants:
        path = config.write(WORK/'negative'/f'{name}.mpas', f'program Negative; {DECL} begin {body} end.\n')
        try:
            apc.build(path, [], WORK/'negative-out'/name, 'debug', target='STM32F401RC', libraries=LIBS)
        except CompatibilityError as exc:
            assert exc.code == 'MP038', str(exc)
            report['negative'].append({'case': name, 'diagnostic': str(exc)})
        else:
            raise AssertionError(name)


def main():
    global WORK
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=WORK)
    parser.add_argument('--report', type=Path, default=ROOT/'reports/dma1-start-validation.json')
    parser.add_argument('--probes-only', action='store_true', help='Run native and ARM probes without the archived import attempt')
    args = parser.parse_args()
    WORK = args.output.resolve()
    source = build_input()
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/run_dma1_buffers.py',
               ROOT/'tests/investigate_native_uart1.py', ROOT/'tests/run_serial_reads.py', ROOT/'apc.py',
               *(ROOT/'libraries/stm32').glob('MikroDMA1*.pas'), *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(),
              'inputHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in (source, buffers.LEGACY)},
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}, 'images': [], 'negative': []}
    try:
        legacy_check(report, source)
        arm_check(report, source)
        negative(report)
        if not args.probes_only:
            with patch.object(serial, 'WORK', WORK/'project-attempt'):
                serial.project_attempt(report, extra_libraries=[config.LIBRARY, 'dma-buffers-f401', 'uart1-f401',
                                        'timer-input-f401', 'dma1-flags-f401', 'tim3-pins-f401', *LIBS],
                                       expected=(None, 95, 'Identifier not found "UIF_TIM2_SR_bit"'))
            assert 'uTimer401.mpas(95,6)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        args.report.write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'frontend rejections')


if __name__ == '__main__':
    main()
