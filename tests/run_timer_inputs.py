"""Exercise F401 external input counters on ARM and compare the native clock order."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError, tokenize
from compat.project import read_source
from compat.targets import TARGETS
from compat.timer_inputs import LIBRARY, RECIPE
import compare_targets as native
from emulator_version import engine_info
import investigate_native_uart1 as bus
import run_dma_buffers as buffers
import run_dma_config as config
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/timer-inputs'
NAME = 'TimerInputProbe'
LISTING = ROOT/'legacy-snapshots/listings-20261207/GozStend/F401.lst'
LEGACY = ROOT/'legacy-snapshots/autonomy-20261206/GozStend/uTim1Ext.mpas'
TIM1, TIM5, GPIO = 0x40010000, 0x40000C00, 0x40020000
RCC = [config.alias(0x40023830, 0), config.alias(0x40023844, 0), config.alias(0x40023840, 3)]
COUNT = [0x89AB, 0x1234ABCD, 0xBA98]


def source_text(body=RECIPE):
    return f'''program {NAME};
var WideCount:DWord;
    Results:array[0..3] of DWord;
procedure OpenCounters;
begin
  {body}
end;
begin
  OpenCounters();
  WideCount := TIM5_CNT;
  Results[0] := TIM1_CNT;
  Results[1] := WideCount;
  Results[2] := Word(TIM5_CNT);
  Results[3] := $600D0099; while true do;
end.
'''


def legacy_check(report):
    text = read_source(LEGACY)[0]
    body = re.search(r'(?is)implementation\s+procedure\s+InitTim1Ext;\s*begin(.*)end;\s*end\.', text)[1]

    def keys(txt):
        return [t.text.lower() for t in tokenize(txt) if t.kind not in {'space', 'comment'}]

    assert keys(body) == keys(RECIPE)
    inventory = json.loads((LISTING.parents[1]/'manifest.json').read_bytes())
    saved = next(item for item in inventory['files'] if ROOT/item['snapshot'].replace('\\', '/') == LISTING)
    assert sha(LISTING) == saved['sha256']
    listing = LISTING.read_text(encoding='cp1251')
    assert listing.index('TIM1_CR1.CEN := 0', listing.index('_InitTim1Ext:')) < listing.index('TIM1EN_bit   := 1', listing.index('_InitTim1Ext:'))
    target = TARGETS['STM32F401RC']
    native.WORK = WORK/'native'
    compiler = native.prepare_native(target)
    source = config.write(WORK/'native-inputs'/(NAME+'.mpas'), source_text())
    out, firmware = native.build_native(compiler, target, source, [])
    gnu = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    binary = out/(NAME+'.bin')
    command = [str(gnu/'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-marm', '-Mforce-thumb', str(binary)]
    dump = out/(NAME+'.disasm.txt')
    dump.write_bytes(subprocess.check_output(command, cwd=out))

    def run():
        return native_execution.native_values(out, firmware, target, compiler, NAME, 3, config.MARKER)

    _, trace, _, _ = bus.trace_uart(run, native_execution, {})
    expected = [['write', config.alias(TIM1, 0), 4, 0], ['write', RCC[1], 4, 1],
                ['write', config.alias(TIM5, 0), 4, 0], ['write', RCC[2], 4, 1]]
    relevant = [row for row in trace if row[0] == 'write' and row[1] in (RCC[1], RCC[2], config.alias(TIM1, 0), config.alias(TIM5, 0))]
    assert relevant == [*expected, ['write', config.alias(TIM1, 0), 4, 1], ['write', config.alias(TIM5, 0), 4, 1]], relevant
    report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': firmware['command'], 'disassembler': command,
                        'binSha256': sha(binary), 'disasmSha256': sha(dump), 'listingSha256': sha(out/(NAME+'.lst')),
                        'savedListingSha256': sha(LISTING), 'legacySourceSha256': sha(LEGACY), 'clockAndEnableTrace': relevant}


def timer_config(base, delay, *, timeout=False):
    values = [(4, 0), (8, 0x57), (0x18, 0x201), (0x24, 0), (0x28, 0), (0x2C, 0xFFFF)]
    if base == TIM1:
        values.append((0x30, 0))
    values += [(0x10, 0), (0x14, 1)]
    events = [('write', base+offset, 4, value) for offset, value in values]
    events += [('read', base+0x10, 4, 0)] * delay
    if not timeout:
        events += [('read', base+0x10, 4, 1), ('write', base+0x10, 4, 0)]
    return events


def cases(out, target):
    launch = [*(('write', addr, 4, 1) for addr in RCC), ('dsb',)]
    guards = [('read', TIM1+0xC, 4, 0), ('read', TIM1+0x20, 4, 0), ('read', TIM5+0xC, 4, 0),
              ('read', TIM5+0x20, 4, 0), ('read', TIM1+0x44, 4, 0)]
    stops = [('write', TIM1, 4, 0), ('write', TIM5, 4, 0)]
    gpio = []
    for offset, mask, value, old in [(4, 0x101, 0, 0xFFFF), (8, 0x30003, 0x20002, 0x55555555),
                                      (12, 0x30003, 0, 0x55555555), (32, 0xF, 2, 0x44444444),
                                      (36, 0xF, 1, 0x55555555), (0, 0x30003, 0x20002, 0x00550000)]:
        gpio.extend([('read', GPIO+offset, 4, old), ('write', GPIO+offset, 4, (old & ~mask) | value)])
    finish = [('write', TIM1, 4, 1), ('write', TIM5, 4, 1), ('read', TIM5+0x24, 4, 0x1234ABCD),
              ('read', TIM1+0x24, 4, 0xDEAD89AB), ('read', TIM5+0x24, 4, 0xFEDCBA98)]
    result = []
    for delay in (0, 3):
        trace = [*launch, *guards, *stops, *timer_config(TIM1, delay), *timer_config(TIM5, delay), *gpio, *finish]
        values, stats = config.observe(out, target, trace, image_name=NAME, result_count=3)
        assert values == COUNT, values
        result.append({'case': f'update-delay-{delay}', 'trace': trace, 'values': values, 'execution': stats})
    for case, trace in [('enabled-channel', [*launch, guards[0], ('read', TIM1+0x20, 4, 1)]),
                        ('enabled-output', [*launch, *guards[:-1], ('read', TIM1+0x44, 4, 0x8000)]),
                        ('update-timeout', [*launch, *guards, *stops, *timer_config(TIM1, 32, timeout=True)])]:
        config.observe(out, target, trace, halt=True, image_name=NAME, result_count=3)
        result.append({'case': case, 'trace': trace, 'halted': True})
    return result


def checks(report):
    source = config.write(WORK/'inputs'/(NAME+'.mpas'), source_text())
    report['inputHashes'][source.relative_to(ROOT).as_posix()] = sha(source)
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            built = apc.build(source, [], out, profile, target=name, libraries=[LIBRARY])
            assert sha(out/(NAME+'.bin')) == built['sha256']
            report['images'].append({'target': name, 'profile': profile, 'imageSha256': built['sha256'],
                                     'disasmSha256': sha(out/(NAME+'.disasm.txt')), 'staticRamBytes': built['staticRamBytes'],
                                     'flashBytes': built['flashBytes'], 'scenarios': cases(out, TARGETS[name])})
    for name, body in [('wrong-trigger', RECIPE.replace('TIM1_SMCR.TS1 := 0', 'TIM1_SMCR.TS1 := 1')),
                       ('partial', 'TIM1_CR1.CEN := 1;'), ('write-cnt', 'TIM5_CNT := 0;')]:
        bad = config.write(WORK/'negative'/f'{name}.mpas', source_text(body))
        try:
            apc.build(bad, [], WORK/'negative-output'/name, 'debug', target='STM32F401RC', libraries=[LIBRARY])
        except CompatibilityError as exc:
            assert exc.code == 'MP032', str(exc)
            report['negative'].append({'case': name, 'diagnostic': str(exc)})
        else:
            raise AssertionError(name)
    with patch.object(serial, 'WORK', WORK/'project-attempt'):
        serial.project_attempt(report, extra_libraries=[config.LIBRARY, buffers.LIBRARY, 'uart1-f401', LIBRARY],
                               expected=(None, 98, 'Identifier not found "FEIF4_DMA1_HISR_bit"'))
    assert 'uTim3DMA401.mpas(98,6)' in report['projectAttempt']['diagnostic']


def main():
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/investigate_native_uart1.py',
               ROOT/'tests/run_serial_reads.py', ROOT/'apc.py', ROOT/'libraries/stm32/MikroTimerInputsF401.pas',
               *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(), 'inputHashes': {},
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}, 'images': [], 'negative': []}
    try:
        legacy_check(report)
        checks(report)
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/timer-input-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'frontend rejections')


if __name__ == '__main__':
    main()
