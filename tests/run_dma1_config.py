"""Check real GozStend DMA1 statements against Defs, CMSIS and a modeled MMIO bus."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
from unittest.mock import patch

import apc
from audit_f401_serial_requirements import cmsis
from compat.dma1_config import LIBRARY
from compat.frontend import CompatibilityError, tokenize
from compat.project import read_source
from compat.targets import TARGETS
import compare_targets as native
from emulator_version import engine_info
import investigate_native_uart1 as bus
import run_dma_config as config
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/dma1-config'
NAME = 'DMA1ConfigProbe'
SOURCE = ROOT/'legacy-snapshots/autonomy-20261206/GozStend/uTim3DMA401.mpas'
DEFS = ROOT/'build/gpio-layer-tests/native-definitions/compiler/Defs'
HEADERS = ROOT/'build/f401-irq-audit'
PROVENANCE = ROOT/'tests/reference/f401-vector-sources.json'
STREAMS = (4, 5, 7, 2)
RCC = 'RCC_AHB1ENR'
TIMERS = tuple(f'TIM3_CCR{i}' for i in range(1, 5))
LIBRARIES = ('tim3-registers-f401', LIBRARY)


def build_input():
    raw, _ = read_source(SOURCE)
    region = raw[raw.index('DMA1EN_bit := 1;'):raw.index('EN_DMA1_S4CR_bit:=1;')]
    tokens = [t for t in tokenize(region) if t.kind not in ('comment', 'space')]
    statements, start = [], 0
    for i, token in enumerate(tokens):
        if token.text != ';':
            continue
        first = tokens[start]
        if re.fullmatch(r'DMA1EN_bit|DMA1_S[2457](CR|PAR|FCR)|\w+_DMA1_S[2457]CR_bit', first.text):
            statements.append(tuple(t.text for t in tokens[start:i]))
        start = i+1
    assert len(statements) == 58, statements
    body = '\n'.join(' '.join(t)+';' for t in statements)
    source = f'''program {NAME};
var Results: array[0..1] of DWord;
begin
  Results[0]:=0;
  {body}
  while (DMA1_S7CR.EN=1) do Inc(Results[0]);
  DMA1_S7CR.EN:=0;
  Results[1]:=$600D0099; while true do;
end.
'''
    return config.write(WORK/'inputs'/(NAME+'.mpas'), source), statements


def verify_definitions(report, statements):
    pinned = json.loads(PROVENANCE.read_bytes())['sources']
    controls = tuple(f'DMA1_S{stream}CR' for stream in STREAMS)
    dma = tuple(f'DMA1_S{stream}{field}' for stream in STREAMS for field in ('CR', 'PAR', 'FCR', 'M0AR', 'NDTR'))
    timers = ('TIM3_CR1', 'TIM3_CR2', 'TIM3_CCMR1_Output', 'TIM3_CCMR2_Output', 'TIM3_EGR', *TIMERS)
    names = (RCC, *dma, *timers)
    aliases = set(row[0] for row in statements if row[0].endswith('_bit'))
    aliases.update(f'EN_{name}_bit' for name in controls)
    report['definitions'] = {}
    for target, header in [('STM32F401CC', 'stm32f401xc.h'), ('STM32F401RC', 'stm32f401xc.h'), ('STM32F401RE', 'stm32f401xe.h')]:
        path, defs = HEADERS/header, DEFS/(target+'.mpas')
        assert sha(path) == pinned[header]['sha256']
        address, bit, macro = cmsis(path.read_text(encoding='ascii'))
        raw, _ = read_source(defs)
        declared = {name: int(number, 16) for name, number in re.findall(
            r'\b(\w+)\s*:\s*dword;\s*absolute\s*0x([\dA-Fa-f]+);\s*volatile;\s*sfr;', raw)}
        legacy_bits = {name: (register, int(number)) for name, register, number in re.findall(
            r'\b(\w+)\s*:\s*sbit\s+at\s+(\w+)\.B(\d+);', raw)}
        registers = {name: address(name) for name in names}
        assert all(declared[name] == value for name, value in registers.items())
        bits = {}
        for alias in sorted(aliases):
            register, declared_bit = legacy_bits[alias]
            expected_bit = macro('RCC_AHB1ENR_DMA1EN_Pos') if alias == 'DMA1EN_bit' else bit(alias)
            assert declared_bit == expected_bit
            bits[alias] = (registers[register], expected_bit)
        report['definitions'][target] = {'definitionsPath': str(defs.relative_to(ROOT)), 'definitionsSha256': sha(defs),
                                         'headerSha256': sha(path), 'headerUrl': pinned[header]['url'],
                                         'wordBytes': 4, 'registers': registers, 'namedBits': bits}
    return registers, bits


def trace(statements, registers, bits, *, old=False, delay=0, timeout=False):
    result = []
    controls = {registers[f'DMA1_S{stream}CR']: 0x30000 for stream in STREAMS}
    first = registers['DMA1_S4CR']
    if delay or timeout:
        controls[first] |= 1
    for name, _, *rhs in statements:
        if name == 'DMA1EN_bit':
            result.append(('write', config.alias(*bits[name]), 4, 1))
            if not old:
                result.append(('dsb',))
            continue
        if name in bits:
            control, bit = bits[name]
            value = int(rhs[0])
            if not old:
                result.append(('read', control, 4, controls[control]))
            result.append(('write', config.alias(control, bit), 4, value))
            controls[control] = (controls[control] & ~(1 << bit)) | (value << bit)
            continue
        address = registers[name]
        control = registers[name[:7]+'CR']
        if not old:
            result.append(('read', control, 4, controls[control]))
            if address == control == first and controls[first] & 1:
                result.append(('write', config.alias(first, 0), 4, 0))
                result.extend([('read', first, 4, controls[first])] * (256 if timeout else delay))
                if timeout:
                    return result
                controls[first] &= ~1
                result.append(('read', first, 4, controls[first]))
        result.append(('write', address, 4, registers[rhs[1]] if rhs[0] == '@' else 0))
        if address == control:
            controls[address] = 0
    last = registers['DMA1_S7CR']
    if old:
        return [*result, ('read', config.alias(last, 0), 4, 0), ('write', config.alias(last, 0), 4, 0)]
    return [*result, ('read', last, 4, controls[last]), ('read', last, 4, controls[last])]


def native_check(report, source, statements, registers, bits):
    target = TARGETS['STM32F401RC']
    native.WORK = WORK/'native'
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, [])
    image = out/(NAME+'.bin')
    dump = out/(NAME+'.disasm.txt')
    tools = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    command = [str(tools/'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-marm', '-Mforce-thumb', str(image)]
    dump.write_bytes(subprocess.check_output(command, cwd=out))

    def run():
        return native_execution.native_values(out, built, target, compiler, NAME, 1, config.MARKER)

    values, actual, _, _ = bus.trace_uart(run, native_execution, {})
    assert values == [0] and [tuple(row) for row in actual] == trace(statements, registers, bits, old=True)
    report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': built['command'], 'disassembler': command,
                        'binSha256': sha(image), 'listingSha256': sha(out/(NAME+'.lst')), 'disasmSha256': sha(dump),
                        'trace': actual}


def arm_check(report, source, statements, registers, bits):
    disabled = trace(statements, registers, bits)
    control = registers['DMA1_S4CR']
    guarded_writes = {
        'active-during-config': config.alias(control, 27),
        'active-before-fcr': registers['DMA1_S4FCR'],
        'active-before-par': registers['DMA1_S4PAR'],
    }
    traces = {'disabled': disabled, 'draining': trace(statements, registers, bits, delay=3),
              'timeout': trace(statements, registers, bits, timeout=True)}
    for case, address in guarded_writes.items():
        check = next(index - 1 for index, event in enumerate(disabled)
                     if event[:3] == ('write', address, 4))
        assert disabled[check][:3] == ('read', control, 4)
        traces[case] = [*disabled[:check], ('read', control, 4, disabled[check][3] | 1)]
    failures = {'timeout', *guarded_writes}
    report['expectedTraces'] = traces
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            built = apc.build(source, [], out, profile, target=name, libraries=LIBRARIES)
            assert sha(out/(NAME+'.bin')) == built['sha256']
            checks = []
            for case, events in traces.items():
                outcome = config.observe(out, TARGETS[name], events, image_name=NAME, halt=case in failures)
                if outcome is None:
                    assert case in failures
                    checks.append({'case': case, 'halted': True})
                else:
                    values, execution = outcome
                    assert values == [0] and case not in failures
                    checks.append({'case': case, 'execution': execution})
            report['images'].append({'target': name, 'profile': profile, 'imageSha256': built['sha256'],
                                     'disasmSha256': sha(out/(NAME+'.disasm.txt')), 'staticRamBytes': built['staticRamBytes'],
                                     'flashBytes': built['flashBytes'], 'checks': checks})


def negative(report):
    for name, body in [('clock-off', 'DMA1EN_bit:=0;'), ('full-cr', 'DMA1_S4CR:=1;'), ('fifo-config', 'DMA1_S4FCR:=1;'),
                       ('wrong-peripheral', 'DMA1_S4PAR:=@USART1_DR;'), ('dynamic-bit', 'HTIE_DMA1_S4CR_bit:=X;'),
                       ('direct-stream-storage', 'APCDMA1Streams[4].NDTR:=1;'),
                       ('direct-alias-storage', 'APCDMA1BitAliases[0]:=1;'),
                       ('direct-configuration-words', 'APCWriteDMA1ConfigWords(4,8,0);')]:
        path = config.write(WORK/'negative'/f'{name}.mpas', f'program Negative;var X:DWord;begin {body} end.\n')
        try:
            apc.build(path, [], WORK/'negative-out'/name, 'debug', target='STM32F401RC', libraries=LIBRARIES)
        except CompatibilityError as exc:
            assert exc.code == 'MP036', str(exc)
            report['negative'].append({'case': name, 'diagnostic': str(exc)})
        else:
            raise AssertionError(name)


def main():
    global WORK
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=WORK)
    parser.add_argument('--report', type=Path, default=ROOT/'reports/dma1-config-validation.json')
    parser.add_argument('--probes-only', action='store_true', help='Run native and ARM probes without the archived import attempt')
    args = parser.parse_args()
    WORK = args.output.resolve()
    source, statements = build_input()
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/audit_f401_serial_requirements.py',
               ROOT/'tests/investigate_native_uart1.py', ROOT/'tests/run_serial_reads.py', ROOT/'apc.py',
               ROOT/'libraries/stm32/MikroDMA1ConfigF401.pas', *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(),
              'inputHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in (source, SOURCE, PROVENANCE)},
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}, 'images': [], 'negative': []}
    try:
        registers, bits = verify_definitions(report, statements)
        native_check(report, source, statements, registers, bits)
        arm_check(report, source, statements, registers, bits)
        negative(report)
        if not args.probes_only:
            with patch.object(serial, 'WORK', WORK/'project-attempt'):
                serial.project_attempt(report, extra_libraries=[config.LIBRARY, 'dma-buffers-f401', 'uart1-f401',
                                        'timer-input-f401', 'dma1-flags-f401', 'tim3-pins-f401', *LIBRARIES],
                                       expected=(None, 274, 'Identifier not found "DMA1_S4M0AR"'))
            assert 'uTim3DMA401.mpas(274,3)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        args.report.write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'frontend rejections')


if __name__ == '__main__':
    main()
