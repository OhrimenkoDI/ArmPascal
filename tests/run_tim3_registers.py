"""Verify TIM3 accesses and binary32-to-counter conversion on real ARM instructions."""
from datetime import datetime, timezone
import json
from pathlib import Path
import struct
import subprocess
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError
from compat.targets import TARGETS
from compat.tim3_registers import LIBRARY
import compare_targets as native
from emulator_version import engine_info
import investigate_native_uart1 as bus
import run_dma_config as config
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/tim3-registers'
NAME = 'TIM3RegisterProbe'
BASE = 0x40000400
RCC = 0x40023840
INPUTS = (0, 1, 2, 3, 10, 17, 127, 375, 625, 1999, 2000, 6000)
WHOLE = [(0, 0), (0, 0), (4, 0), (0x0C, 0), (0x18, 0x6868), (0x1C, 0x6868), (0x20, 0),
         (0x24, 0), (0x28, 27), (0x2C, 59999), (0x34, 65535), (0x38, 0), (0x3C, 0), (0x40, 0)]
BITS = [(0, 0, 0), (0, 0, 0), (0, 1, 0), (0, 2, 1), (0, 4, 0), (0, 7, 1), (4, 3, 1),
        *((0x0C, bit, 1) for bit in (1, 2, 3, 4, 9, 10, 11, 12)),
        *((0x20, bit, 1) for bit in (0, 4, 8, 12)), (0x14, 0, 1), (0, 0, 1), (0, 0, 0)]
BODY = '''RCC_APB1ENR.TIM3EN := 1;
TIM3_CR1 := 0; TIM3_CR1 := 0; TIM3_CR2 := 0; TIM3_DIER := 0;
TIM3_CCMR1_Output := %0110100001101000; TIM3_CCMR2_Output := 0x6868; TIM3_CCER := 0;
TIM3_CNT := 0; TIM3_PSC := 28-1; TIM3_ARR := 20000*3-1;
TIM3_CCR1 := 0xFFFF; TIM3_CCR2 := 0; TIM3_CCR3 := 0; TIM3_CCR4 := 0;
CEN_TIM3_CR1_bit := 0; CEN_TIM3_CR1_bit := 0; UDIS_TIM3_CR1_bit := 0; URS_TIM3_CR1_bit := 1;
DIR_TIM3_CR1_bit := 0; ARPE_TIM3_CR1_bit := 1; CCDS_TIM3_CR2_bit := 1;
CC1IE_TIM3_DIER_bit := 1; CC2IE_TIM3_DIER_bit := 1; CC3IE_TIM3_DIER_bit := 1; CC4IE_TIM3_DIER_bit := 1;
CC1DE_TIM3_DIER_bit := 1; CC2DE_TIM3_DIER_bit := 1; CC3DE_TIM3_DIER_bit := 1; CC4DE_TIM3_DIER_bit := 1;
CC1E_TIM3_CCER_bit := 1; CC2E_TIM3_CCER_bit := 1; CC3E_TIM3_CCER_bit := 1; CC4E_TIM3_CCER_bit := 1;
UG_TIM3_EGR_bit := 1; CEN_TIM3_CR1_bit := 1; CEN_TIM3_CR1_bit := 0;
'''
ADDRESS_BINDINGS = [(4, 0x40000434), (5, 0x40000438), (7, 0x4000043C), (2, 0x40000440)]


def build_input(native_source=False):
    # The owned test captures the translated address operand in RAM.
    # The actual DMA1 PAR register writes belong to the separate DMA stage.
    bindings = [f'DMA1_S{stream}PAR' for stream, _ in ADDRESS_BINDINGS]
    phases = '\n'.join(f'{name} := @TIM3_CCR{channel};' for channel, name in enumerate(bindings, 1))
    if native_source:
        declaration = ''
        saved = '\n'.join(f'Results[{i}]:=${address:X};' for i, (_, address) in enumerate(ADDRESS_BINDINGS))
    else:
        declaration = ','.join(bindings)+': DWord;'
        saved = '\n'.join(f'Results[{i}]:={name};' for i, name in enumerate(bindings))
    body = '\n'.join(f'Apply({operand});' for operand in INPUTS)
    source = f'''program {NAME};
var Results:array[0..4] of DWord; {declaration}
procedure Apply(Operand: Word);
begin
  TIM3_CCR1 := Operand*3.528;
  TIM3_CCR2 := Operand*10.5;
  TIM3_CCR3 := Operand*3;
  TIM3_CCR4 := Operand*1.3;
end;
begin
{BODY}
{phases}
{body}
{saved}
Results[4]:=$600D0099; while true do;
end.
'''
    return config.write(WORK/('native-input' if native_source else 'inputs')/(NAME+'.mpas'), source)


def f32(val):
    return struct.unpack('<f', struct.pack('<f', val))[0]


def expected(*, old):
    trace = [('write', config.alias(RCC, 1), 4, 1)]
    if not old:
        trace.append(('dsb',))
    trace.extend(('write', BASE+register, 4, value) for register, value in WHOLE)
    for register, bit, value in BITS:
        address = BASE+register if register == 0x14 and not old else config.alias(BASE+register, bit)
        trace.append(('write', address, 4, value))
    if old:
        trace.extend(('write', 0x40026018+0x18*stream, 4, address) for stream, address in ADDRESS_BINDINGS)
    for operand in INPUTS:
        # A nonnegative product of a Word and a binary32 has an exact
        # representation in Python's binary64. Native truncates both steps.
        trace.extend(('write', BASE+offset, 4, int(operand*f32(factor)))
                     for offset, factor in [(0x34, 3.528), (0x38, 10.5), (0x3C, 3), (0x40, 1.3)])
    return trace


def native_check(report, source):
    target = TARGETS['STM32F401RC']
    native.WORK = WORK/'native'
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, [])
    image = out/(NAME+'.bin')
    dump = out/(NAME+'.disasm.txt')
    toolchain = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    command = [str(toolchain/'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-marm', '-Mforce-thumb', str(image)]
    dump.write_bytes(subprocess.check_output(command, cwd=out))
    instructions = dump.read_text(encoding='ascii').lower()
    assert 'vcvtr.u32.f32' in instructions and '12582912' in instructions

    def run():
        return native_execution.native_values(out, built, target, compiler, NAME, 4, config.MARKER)

    values, trace, _, _ = bus.trace_uart(run, native_execution, {})
    assert values == [address for _, address in ADDRESS_BINDINGS]
    assert [tuple(row) for row in trace] == expected(old=True), trace
    report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': built['command'], 'disassembler': command,
                        'binSha256': sha(image), 'listingSha256': sha(out/(NAME+'.lst')), 'disasmSha256': sha(dump),
                        'trace': trace, 'values': values}


def arm_check(report, source):
    events = expected(old=False)
    report['expectedTrace'] = events
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            built = apc.build(source, [], out, profile, target=name, libraries=['tim3-pins-f401', LIBRARY])
            assert sha(out/(NAME+'.bin')) == built['sha256']
            dump = out/(NAME+'.disasm.txt')
            assert 'umull' in dump.read_text(encoding='ascii').lower()
            values, execution = config.observe(out, TARGETS[name], events, image_name=NAME, result_count=4)
            assert values == [address for _, address in ADDRESS_BINDINGS]
            report['images'].append({'target': name, 'profile': profile, 'imageSha256': built['sha256'],
                                     'disasmSha256': sha(dump), 'staticRamBytes': built['staticRamBytes'],
                                     'flashBytes': built['flashBytes'], 'execution': execution})


def negative(report):
    for name, body in [('reserved-bits', 'TIM3_CR1:=$8000;'), ('unsupported-read', 'X:=TIM3_PSC;'),
                       ('zero-event', 'UG_TIM3_EGR_bit:=0;'), ('wrong-dma-stream', 'DMA1_S2PAR:=@TIM3_CCR1;'),
                       ('direct-alias', 'MikroTIM3RegistersF401.APCTIM3Aliases[0]:=1;'),
                       ('float-counter', 'TIM3_PSC:=X*3.528;')]:
        path = config.write(WORK/'negative'/f'{name}.mpas', f'program Negative;var X,DMA1_S2PAR:DWord;begin {body} end.\n')
        try:
            apc.build(path, [], WORK/'negative-out'/name, 'debug', target='STM32F401RC', libraries=[LIBRARY])
        except CompatibilityError as exc:
            assert exc.code == 'MP035', str(exc)
            report['negative'].append({'case': name, 'diagnostic': str(exc)})
        else:
            raise AssertionError(name)
    for name, body in [('overflow', 'X:=65536; TIM3_PSC:=X;'), ('literal-overflow', 'TIM3_PSC:=65535+1;'),
                       ('signed-underflow', 'X:=0; TIM3_ARR:=X-1;'),
                       ('scaled-overflow', 'X:=65535; TIM3_CCR1:=X*3.528;')]:
        path = config.write(WORK/'negative'/f'{name}.mpas', f'''program {NAME};
var X: DWord; Results: array[0..1] of DWord;
begin {body} Results[0]:=0; Results[1]:=$600D0099; while true do; end.
''')
        for profile in ('debug', 'release'):
            out = WORK/'negative-out'/name/profile
            target = TARGETS['STM32F401RC']
            built = apc.build(path, [], out, profile, target=target.name, libraries=[LIBRARY])
            config.observe(out, target, [], halt=True, image_name=NAME)
            report['negative'].append({'case': name, 'profile': profile, 'imageSha256': built['sha256'], 'haltBeforeMMIO': True})


def main():
    source, old = build_input(), build_input(native_source=True)
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/investigate_native_uart1.py',
               ROOT/'tests/run_serial_reads.py', ROOT/'apc.py', ROOT/'libraries/stm32/MikroTIM3RegistersF401.pas',
               ROOT/'libraries/stm32/MikroTIM3PinsF401.pas', *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(),
              'inputHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in (source, old)},
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}, 'images': [], 'negative': []}
    try:
        native_check(report, old)
        arm_check(report, source)
        negative(report)
        with patch.object(serial, 'WORK', WORK/'project-attempt'):
            serial.project_attempt(report, extra_libraries=[config.LIBRARY, 'dma-buffers-f401', 'uart1-f401',
                                    'timer-input-f401', 'dma1-flags-f401', 'tim3-pins-f401', LIBRARY],
                                   expected=(None, 248, 'Identifier not found "DMA1EN_bit"'))
        assert 'uTim3DMA401.mpas(248,3)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/tim3-register-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'negative checks passed')


if __name__ == '__main__':
    main()
