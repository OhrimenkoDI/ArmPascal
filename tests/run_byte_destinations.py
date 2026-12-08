"""Verify integer byte destinations, preserved neighbors and distinct Thumb stores."""

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError
from compat.targets import TARGETS
import compare_targets as native
from emulator_version import engine_info
import run_dma_config as config
import run_record_layout as layout
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha
from run_unit_formal_names import LIBS
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE


ROOT = apc.ROOT
WORK = ROOT/'build/byte-destinations'
NAME = 'ByteDestinationProbe'
UNIT = 'unit ByteStore; var Wide: DWord; implementation end.\n'
PROGRAM = f'''program {NAME};
uses ByteStore;
var ShortValue, Source: Integer;
    Results: array[0..6] of DWord;
procedure Update(var Value:Integer; Input:Integer);
begin
  Lo(Value):=Hi(Input);
  Results[0]:=Word(Value);
  Hi(Value):=Lo(Input);
  Results[1]:=Word(Value);
end;
begin
  Source:=$1234; ShortValue:=Integer($ABCD);
  Update(ShortValue,Source);
  Wide:=$A1B2C3D4;
  Lo(Wide):=Lo(Source); Results[2]:=Wide;
  Hi(Wide):=Hi(Source); Results[3]:=Wide;
  Higher(Wide):=Hi(ShortValue); Results[4]:=Wide;
  Highest(Wide):=Lo(ShortValue); Results[5]:=Wide;
  Results[6]:=$600D0099; while true do;
end.
'''
EXPECTED = [0xAB12, 0x3412, 0xA1B2C334, 0xA1B21234, 0xA1341234, 0x12341234]
EXPECTED_WRITES = [('shortvalue', 0, 0x12), ('shortvalue', 1, 0x34), ('wide', 0, 0x34),
                   ('wide', 1, 0x12), ('wide', 2, 0x34), ('wide', 3, 0x12)]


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
    values = native_execution.native_values(out, built, target, compiler, NAME, 6, config.MARKER)
    assert values == EXPECTED
    report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': built['command'], 'disassembler': command,
                        'binSha256': sha(image), 'listingSha256': sha(out/(NAME+'.lst')), 'disasmSha256': sha(dump),
                        'values': values}


def check_writes(out, target):
    symbols = {p[2]: int(p[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines() if len(p:=line.split()) == 3}
    objects = {name: (next(value for symbol, value in symbols.items() if symbol.endswith('_$$_'+name.upper())), width)
               for name, width in [('shortvalue', 2), ('wide', 4)]}
    original = layout.Uc
    writes = []

    def factory(*args):
        cpu = original(*args)
        run = cpu.emu_start
        entered_main = False

        def reached_main(uc, pc, width, user):
            nonlocal entered_main
            entered_main = True

        def watch(uc, access, addr, width, value, user):
            if entered_main and width == 1:
                for name, (base, size) in objects.items():
                    if base <= addr < base+size:
                        writes.append((name, addr-base, value))

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_CODE, reached_main, begin=symbols['PASCALMAIN'], end=symbols['PASCALMAIN'])
            cpu.hook_add(UC_HOOK_MEM_WRITE, watch)
            return run(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(layout, 'Uc', factory):
        values, execution = layout.observe(out, NAME, 6, config.MARKER, target)
    assert values == EXPECTED and writes == EXPECTED_WRITES, (values, writes)
    return {'values': values, 'byteWrites': writes, 'execution': execution}


def main():
    source = config.write(WORK/'inputs'/(NAME+'.mpas'), PROGRAM)
    unit = config.write(WORK/'inputs/ByteStore.mpas', UNIT)
    tracked = [Path(__file__), ROOT/'tests/run_record_layout.py', ROOT/'tests/run_serial_reads.py', ROOT/'apc.py',
               ROOT/'compat/byte_extractors.py', ROOT/'compat/frontend.py', ROOT/'compat/runtime/MikroCompat.pas']
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(), 'images': [],
              'inputHashes': {path.relative_to(ROOT).as_posix(): sha(path) for path in (source, unit)},
              'sourceHashes': {path.relative_to(ROOT).as_posix(): sha(path) for path in tracked}}
    try:
        native_check(report, source, unit)
        for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE', 'STM32G030F6', 'STM32F767ZI', 'STM32H743VI'):
            for profile in ('debug', 'release'):
                out = WORK/name/profile
                build = apc.build(source, [unit], out, profile, target=name)
                data = check_writes(out, TARGETS[name])
                report['images'].append({'target': name, 'profile': profile, 'imageSha256': build['sha256'],
                                         'disasmSha256': sha(out/(NAME+'.disasm.txt')), **data})
        bad = config.write(WORK/'bad/Expression.mpas', 'program Expression; var I:Word; begin Lo(I+1):=42; end.\n')
        try:
            apc.build(bad, [], WORK/'negative-expression', 'debug', target='STM32F401RC')
        except CompatibilityError as exc:
            assert exc.code == 'MP040'
            report['expressionRejected'] = str(exc)
        else:
            raise AssertionError('An expression was accepted as byte storage')
        bad = config.write(WORK/'bad'/(NAME+'.mpas'), f'''program {NAME};
var I:Word; Results:array[0..1] of DWord;
begin Highest(I):=42; Results[0]:=I; Results[1]:=$600D0099; while true do;end.
''')
        for profile in ('debug', 'release'):
            out = WORK/f'negative-width-{profile}'
            apc.build(bad, [], out, profile, target='STM32F401RC')
            config.observe(out, TARGETS['STM32F401RC'], [], image_name=NAME, halt=True)
        report['outOfWidthHalted'] = ['debug','release']
        with patch.object(serial, 'WORK', WORK/'project-attempt'):
            serial.project_attempt(report, extra_libraries=[*LIBS, 'timer-tick-f401', 'delay-f401'],
                                   expected=(None, 417, 'Incompatible types'))
        assert 'uADXL345Soft.mpas(417,40)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/byte-destinations-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed byte writes and independently calculated values')


if __name__ == '__main__':
    main()
