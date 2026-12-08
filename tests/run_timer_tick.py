"""Verify the F401 TIM2 setup and read/clear instructions for its UIF flag."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError
from compat.project import read_source
from compat.targets import TARGETS
from compat.timer_tick import LIBRARY, RECIPE
import compare_targets as native
from emulator_version import engine_info
import investigate_native_uart1 as bus
import run_dma_config as config
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha
from run_unit_formal_names import LIBS


ROOT = apc.ROOT
WORK = ROOT/'build/timer-tick'
NAME = 'TimerTickProbe'
LEGACY = ROOT/'legacy-snapshots/autonomy-20261206/GozStend/uTimer401.mpas'
TIMER = 0x40000000
CLOCK = config.alias(0x40023840, 0)
SR = TIMER+0x10


def source_text(body=RECIPE):
    return f'''program {NAME};
var Results: array[0..1] of DWord;
begin
  Results[0]:=0;
  {body}
  if UIF_TIM2_SR_bit then begin UIF_TIM2_SR_bit:=0; Inc(Results[0]); end;
  Results[1]:=$600D0099; while true do;
end.
'''


def legacy_check(report, source):
    original, _ = read_source(LEGACY)
    assert 'TIM2_PSC  := 84-1;' in original and 'TIM2_ARR  := 20000;' in original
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

    values, trace, _, _ = bus.trace_uart(run, native_execution, {SR: 3})
    stop = config.alias(TIMER, 0)
    assert trace[:3] == [['write', stop, 4, 0], ['write', CLOCK, 4, 1], ['write', stop, 4, 0]]
    assert not any(row[1] == TIMER+0x14 for row in trace)
    assert trace[-2:] == [['read', config.alias(SR, 0), 4, 1], ['write', config.alias(SR, 0), 4, 0]]
    assert values == [1]
    report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': built['command'], 'disassembler': command,
                        'binSha256': sha(image), 'listingSha256': sha(out/(NAME+'.lst')), 'disasmSha256': sha(dump),
                        'trace': trace}


def traces():
    clock = [('write', CLOCK, 4, 1), ('dsb',)]
    guard = [('read', TIMER+0x20, 4, 0), ('read', TIMER+0x08, 4, 0), ('read', TIMER+0x0C, 4, 0)]
    setup = [('write', TIMER+offset, 4, value) for offset, value in
             [(0, 0x80), (0x0C, 0), (0x24, 0), (0x28, 83), (0x2C, 20000), (0x34, 0), (0x10, 0x1E5E), (0x14, 1)]]
    running = [('read', SR, 4, 3), ('write', SR, 4, 0x1E5E), ('write', 0xE000E100, 4, 1 << 28),
               ('write', TIMER+0x0C, 4, 1), ('write', TIMER, 4, 0x81)]
    start = [*clock, *guard, *setup]
    return [
        ('no-irq', [*start, *running, ('read', SR, 4, 2)], [0]),
        ('delayed-update-and-irq', [*start, ('read', SR, 4, 2), ('read', SR, 4, 2), *running,
                                    ('read', SR, 4, 3), ('write', SR, 4, 0x1E5E)], [1]),
        ('update-timeout', [*start, *([('read', SR, 4, 2)]*32)], None),
        ('channel-active', [*clock, ('read', TIMER+0x20, 4, 1)], None),
    ]


def main():
    source = config.write(WORK/'inputs'/(NAME+'.mpas'), source_text())
    inputs = (source, LEGACY)
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/investigate_native_uart1.py',
               ROOT/'tests/run_serial_reads.py', ROOT/'apc.py', ROOT/'libraries/stm32/MikroTimerTickF401.pas',
               *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(),
              'inputHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in inputs},
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}, 'images': [], 'negative': []}
    try:
        legacy_check(report, source)
        cases = traces()
        report['expectedTraces'] = {name: events for name, events, _ in cases}
        for target in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
            for profile in ('debug', 'release'):
                out = WORK/target/profile
                build = apc.build(source, [], out, profile, target=target, libraries=['nvic-f401', LIBRARY])
                checks = []
                for case, events, expected in cases:
                    result = config.observe(out, TARGETS[target], events, image_name=NAME, halt=(expected is None))
                    if expected is None:
                        assert result is None
                        checks.append({'case': case, 'halted': True})
                    else:
                        values, execution = result
                        assert values == expected
                        checks.append({'case': case, 'values': values, 'execution': execution})
                report['images'].append({'target': target, 'profile': profile, 'imageSha256': build['sha256'],
                                         'disasmSha256': sha(out/(NAME+'.disasm.txt')), 'staticRamBytes': build['staticRamBytes'],
                                         'flashBytes': build['flashBytes'], 'checks': checks})
        for name, body in [('wrong-period', RECIPE.replace('20000', '19999')), ('flag-set', 'UIF_TIM2_SR_bit:=1;'),
                           ('partial-setup', 'TIM2EN_bit:=1;')]:
            path = config.write(WORK/'negative'/f'{name}.mpas', source_text(body))
            try:
                apc.build(path, [], WORK/'negative-out'/name, 'debug', target='STM32F401RC', libraries=['nvic-f401', LIBRARY])
            except CompatibilityError as exc:
                assert exc.code == 'MP039', str(exc)
                report['negative'].append({'case': name, 'diagnostic': str(exc)})
            else:
                raise AssertionError(name)
        with patch.object(serial, 'WORK', WORK/'project-attempt'):
            serial.project_attempt(report, extra_libraries=[*LIBS, LIBRARY],
                                   expected=(None, 74, 'Identifier not found "Delay_1ms"'))
        assert 'uHX711.mpas(74,3)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/timer-tick-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'frontend rejections')


if __name__ == '__main__':
    main()
