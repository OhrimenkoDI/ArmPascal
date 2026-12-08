"""Verify GPIO aliases exported by directly imported legacy units."""

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject
from compat.targets import TARGETS
import compare_targets as native
from emulator_version import engine_info
import investigate_native_uart1 as bus
import run_dma_config as config
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha
from run_unit_formal_names import LIBS


ROOT = apc.ROOT
WORK = ROOT/'build/imported-sbit'
NAME = 'ImportedSBitProbe'
UNIT = 'unit SignalPorts; var DTR:sbit at GPIOB_IDR.8; LEDB:sbit at GPIOC_ODR.13; implementation end.\n'
SOURCE = f'''program {NAME};
uses SignalPorts;
var Results: array[0..1] of DWord;
begin
  if DTR=1 then LEDB:=1 else LEDB:=0;
  Results[0]:=DTR;
  Results[1]:=$600D0099; while true do;
end.
'''
IDR, ODR = 0x40020410, 0x40020814
DTR, LED = config.alias(IDR, 8), config.alias(ODR, 13)


def native_check(report, source, unit):
    target = TARGETS['STM32F401RC']
    native.WORK = WORK/'native'
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, [unit])
    image = out/(NAME+'.bin')
    dump = out/(NAME+'.disasm.txt')
    gnu = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    command = [str(gnu/'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-marm', '-Mforce-thumb', str(image)]
    dump.write_bytes(subprocess.check_output(command, cwd=out))

    def run():
        return native_execution.native_values(out, built, target, compiler, NAME, 1, config.MARKER)

    cases = []
    for level in (0, 1):
        values, trace, _, _ = bus.trace_uart(run, native_execution, {IDR: 0xAA00 | (level << 8), ODR: 0x5555})
        assert values == [level] and trace == [['read', DTR, 4, level], ['write', LED, 4, level], ['read', DTR, 4, level]]
        cases.append({'level': level, 'trace': trace})
    report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': built['command'], 'disassembler': command,
                        'binSha256': sha(image), 'listingSha256': sha(out/(NAME+'.lst')), 'disasmSha256': sha(dump),
                        'cases': cases}


def negative(report):
    report['negative'] = []
    second = 'unit Second;var DTR:DWord;implementation end.'
    for name, program, owners in [
        ('local-shadow', 'uses SignalPorts; var DTR: Byte; begin if DTR=1 then LEDB:=1; end.', [UNIT]),
        ('public-conflict', 'uses SignalPorts, Second; begin if DTR=1 then LEDB:=1; end.', [UNIT, second]),
        ('address', 'uses SignalPorts; var X:DWord; begin X:=DWord(@DTR); end.', [UNIT]),
        ('read-only', 'uses SignalPorts; begin DTR:=1; end.', [UNIT]),
    ]:
        src = 'program Bad; '+program
        project = StringProject([src, *owners], ['Bad.mpas', 'SignalPorts.mpas', 'Second.mpas'][:len(owners)+1])
        try:
            translate(src, 'Bad.mpas', target='STM32F401RC', project_string_storage=project)
        except CompatibilityError as error:
            assert error.code == 'MP022'
            report['negative'].append({'case': name, 'diagnostic': str(error)})
        else:
            raise AssertionError(name)
    private = 'unit SignalPorts; implementation var DTR:sbit at GPIOB_IDR.8; end.'
    src = 'program Unimported; uses SignalPorts; var X:DWord; begin X:=DTR; end.'
    project = StringProject([src, private], ['Unimported.mpas', 'SignalPorts.mpas'])
    code, mapping = translate(src, 'Unimported.mpas', target='STM32F401RC', project_string_storage=project)
    assert 'X:=DTR' in code and not mapping['requiresGPIO']
    report['privateAliasNotLowered'] = True


def main():
    source = config.write(WORK/'inputs'/(NAME+'.mpas'), SOURCE)
    unit = config.write(WORK/'inputs/SignalPorts.mpas', UNIT)
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/run_serial_reads.py',
               ROOT/'compat/sbit_bindings.py', ROOT/'compat/sbits.py', ROOT/'compat/gpio.py']
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(), 'images': [],
              'inputHashes': {path.relative_to(ROOT).as_posix(): sha(path) for path in (source, unit)},
              'sourceHashes': {path.relative_to(ROOT).as_posix(): sha(path) for path in tracked}}
    try:
        native_check(report, source, unit)
        for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
            for profile in ('debug', 'release'):
                out = WORK/name/profile
                build = apc.build(source, [unit], out, profile, target=name)
                checks = []
                for level in (0, 1):
                    events = [('read', DTR, 4, level), ('write', LED, 4, level), ('read', DTR, 4, level)]
                    values, stats = config.observe(out, TARGETS[name], events, image_name=NAME)
                    assert values == [level]
                    checks.append({'level': level, 'trace': events, 'execution': stats})
                report['images'].append({'target': name, 'profile': profile, 'imageSha256': build['sha256'],
                                         'disasmSha256': sha(out/(NAME+'.disasm.txt')), 'checks': checks})
        negative(report)
        with patch.object(serial, 'WORK', WORK/'project-attempt'):
            serial.project_attempt(report, extra_libraries=[*LIBS, 'timer-tick-f401', 'delay-f401', 'integer-sqrt-f401'],
                                   expected=(None, 45, 'Identifier not found "PE_I2C1_CR1_bit"'))
        assert 'uADXL345401.mpas(45,7)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/imported-sbits-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed exported bit access')


if __name__ == '__main__':
    main()
