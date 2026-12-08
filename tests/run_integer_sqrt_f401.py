"""Compare integer square-root assignments to exact arithmetic and mPARM."""

from datetime import datetime, timezone
import json
import math
from pathlib import Path
import random
import struct
import subprocess
from unittest.mock import patch

import apc
from compat.frontend import translate
from compat.integer_sqrt import LIBRARY
from compat.targets import TARGETS
import compare_targets as native
from emulator_version import engine_info
import run_dma_config as config
import run_record_layout as layout
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha
from run_unit_formal_names import LIBS


ROOT = apc.ROOT
WORK = ROOT/'build/integer-sqrt'
NAME = 'IntegerSqrtProbe'
EDGES = [0, 0x80000000, 1, 0x3F7FFFFF, 0x3F800000, 0x407FFFFF, 0x40800000, 0x417FFFFF, 0x41800000,
         0x41800001, 0x42C7FFFF, 0x42C80000, 0x4E7FFFFF, 0x4E800000, 0x4F800000, 0x5E7FFFFF, 0x5E800000,
         0x7F7FFFFF, 0x7F800000, 0x7FC00000, 0xFF800000, 0xBF800000]
RANDOM = random.Random(401)
INPUTS = [*EDGES, *(RANDOM.randrange(0x3F800000, 0x7F800000) for _ in range(96))]


def reference(bits):
    value, = struct.unpack('<f', struct.pack('<I', bits))
    root = min(math.isqrt(int(value)), 0x7FFFFFFF) if value > 0 and math.isfinite(value) else 0
    result = ((root + 0x8000) & 0xFFFF)-0x8000
    return result & 0xFFFFFFFF


def make_program():
    count = len(INPUTS)
    words = ',\n'.join(f'${bits:08X}' for bits in INPUTS)
    return f'''program {NAME};
const Samples:array[0..{count-1}] of DWord = ({words});
var Value:Real; Raw:^DWord; I:Word;
    Result16:Integer; Results:array[0..{count}] of DWord;
begin
  Raw:=@Value;
  for I:=0 to {count-1} do begin
    Raw^:=Samples[I];
    Result16:=Sqrt(Value);
    Results[I]:=DWord(LongInt(Result16));
  end;
  Results[{count}]:=$600D0099; while true do;
end.
'''


def native_check(report, source, expected):
    target = TARGETS['STM32F401RC']
    native.WORK = WORK/'native'
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, [], libraries=['__Lib_Trigon.emcl'])
    image = out/(NAME+'.bin')
    dump = out/(NAME+'.disasm.txt')
    gnu = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    command = [str(gnu/'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-marm', '-Mforce-thumb', str(image)]
    dump.write_bytes(subprocess.check_output(command, cwd=out))
    values = native_execution.native_values(out, built, target, compiler, NAME, len(INPUTS), config.MARKER)
    known_edges = {1: 0xFFFFFFFF, 0x5E7FFFFF: 0xFFFFFF80}
    assert values[:len(EDGES)] == [known_edges.get(bits, want) for bits, want in zip(EDGES, expected)]
    differences = [{'inputBits': hex(bits), 'native': got, 'independent': want}
                   for bits, got, want in zip(INPUTS, values, expected) if got != want]
    report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': built['command'], 'disassembler': command,
                        'binSha256': sha(image), 'listingSha256': sha(out/(NAME+'.lst')), 'disasmSha256': sha(dump),
                        'values': values, 'differences': differences}


def lower_scope_check():
    fixtures = [
        'program P; var X,Y:Real; begin X:=Sqrt(Y); end.',
        'program P; var X:Integer; Y:Real; begin X:=Sqrt(Y)+1; end.',
        'program P; var X:Integer; function Sqrt(V:Word):Word;begin Result:=V;end; begin X:=Sqrt(1); end.',
    ]
    for source in fixtures:
        code, _ = translate(source, target='STM32F401RC', libraries=[LIBRARY])
        assert 'MikroSqrtInt16' not in code, code


def main():
    source = config.write(WORK/'inputs'/(NAME+'.mpas'), make_program())
    tracked = [Path(__file__), ROOT/'tests/run_serial_reads.py', ROOT/'compat/integer_sqrt.py',
               ROOT/'compat/frontend.py', ROOT/'compat/libraries.py', ROOT/'libraries/stm32/MikroIntegerSqrtF401.pas']
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(), 'images': [],
              'inputHashes': {source.relative_to(ROOT).as_posix(): sha(source)}, 'inputBits': [hex(v) for v in INPUTS],
              'sourceHashes': {path.relative_to(ROOT).as_posix(): sha(path) for path in tracked}}
    try:
        expected = [reference(bits) for bits in INPUTS]
        report['expected'] = expected
        native_check(report, source, expected)
        lower_scope_check()
        report['scopeChecks'] = 3
        for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
            for profile in ('debug', 'release'):
                out = WORK/name/profile
                build = apc.build(source, [], out, profile, target=name, libraries=[LIBRARY])
                values, execution = layout.observe(out, NAME, len(INPUTS), config.MARKER, TARGETS[name])
                assert values == expected, [(hex(bits), actual, want) for bits, actual, want in zip(INPUTS, values, expected) if actual != want]
                report['images'].append({'target': name, 'profile': profile, 'imageSha256': build['sha256'],
                                         'disasmSha256': sha(out/(NAME+'.disasm.txt')), 'staticRamBytes': build['staticRamBytes'],
                                         'flashBytes': build['flashBytes'], 'execution': execution})
        with patch.object(serial, 'WORK', WORK/'project-attempt'):
            serial.project_attempt(report, extra_libraries=[*LIBS, 'timer-tick-f401', 'delay-f401', LIBRARY],
                                   expected=(None, 45, 'Identifier not found "PE_I2C1_CR1_bit"'))
        assert 'uADXL345401.mpas(45,7)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/integer-sqrt-f401-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed,', len(INPUTS), 'values per image,',
          len(report['native']['differences']), 'native deviations')


if __name__ == '__main__':
    main()
