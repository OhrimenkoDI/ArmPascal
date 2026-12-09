"""Verify four static TIM3 Word buffers and the generated DMA1 M0AR/NDTR writes."""
import argparse
from datetime import datetime, timezone
from itertools import product
import json
from pathlib import Path
import re
import struct
import subprocess
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError
from compat.project import read_source
from compat.targets import TARGETS
import compare_targets as native
from emulator_version import engine_info
import investigate_native_uart1 as bus
import run_dma_config as config
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M4)


ROOT = apc.ROOT
WORK = ROOT/'build/dma1-buffers'
NAME = 'DMA1BuffersProbe'
LEGACY = ROOT/'legacy-snapshots/autonomy-20261206/GozStend/uTim3DMA401.mpas'
LIBS = ['dma1-config-f401', 'dma1-buffers-f401']
STREAMS = (4, 5, 7, 2)
RCC = config.alias(0x40023830, 21)
COUNT = 75


def build_input():
    raw, _ = read_source(LEGACY)
    definition = re.search(r'(?im)^\s*cArCount\s*=\s*\d+;', raw)[0].strip()
    alias = re.search(r'(?im)^\s*tarTIM\s*=\s*array[^;]+;', raw)[0].strip()
    bindings = []
    for line in raw.splitlines():
        code = line.split('//', 1)[0].split('{}', 1)[0].strip()
        if re.fullmatch(r'DMA1_S[2457](?:M0AR|NDTR)\s*:=.*;', code):
            bindings.append(code)
    assert len(bindings) == 8
    body = '\n'.join(bindings)
    spans = '\n'.join(f'Results[{i-1}]:=SizeOf(arTIM3Ch{i});' for i in range(1, 5))
    values = '\n'.join(f'Results[{i+3}]:=DWord(@arTIM3Ch{i}[0]);' for i in range(1, 5))
    source = f'''program {NAME};
const {definition}
type {alias}
var arTIM3Ch1,arTIM3Ch2,arTIM3Ch3:tarTIM;
    arTIM3Ch4:array[0..cArCount-1] of Word;
    Results:array[0..8] of DWord;
begin
  DMA1EN_bit:=1;
  {body}
  {spans}
  {values}
  Results[8]:=$600D0099; while true do;
end.
'''
    return config.write(WORK/'inputs'/(NAME+'.mpas'), source)


def write_operations(buffers, *, old=False, active=None):
    events = [('write', RCC, 4, 1)]
    if not old:
        events.append(('dsb',))
    for stream, address in zip(STREAMS, buffers):
        control = 0x40026010+0x18*stream
        if not old:
            events.append(('read', control, 4, int(stream == active)))
        if stream == active:
            break
        events.extend([('write', control+12, 4, address), ('write', control+4, 4, COUNT)])
    return events


def validate_addresses(target, addresses):
    for address in addresses:
        assert address % 2 == 0 and target.ram_base <= address <= target.ram_base+target.ram_bytes-2*COUNT
        assert all(address == other or abs(address-other) >= 2*COUNT for other in addresses)
    assert len(set(addresses)) == 4


def native_check(report, source):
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
        return native_execution.native_values(out, built, target, compiler, NAME, 8, config.MARKER)

    values, actual, _, _ = bus.trace_uart(run, native_execution, {})
    assert values[:4] == [2*COUNT]*4
    validate_addresses(target, values[4:])
    assert [tuple(row) for row in actual] == write_operations(values[4:], old=True)
    report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': built['command'], 'disassembler': command,
                        'binSha256': sha(image), 'listingSha256': sha(out/(NAME+'.lst')), 'disasmSha256': sha(dump),
                        'trace': actual, 'values': values}


def validate_word_range(path, target):
    image = path / (NAME + '.bin')
    payload = image.read_bytes()
    listing = image.with_suffix('.symbols.txt').read_text().splitlines()
    symbols = {parts[2]: int(parts[0], 16) for line in listing if len(parts := line.split()) == 3}
    entry = next(address for name, address in symbols.items() if 'APCVALIDDMA1WORDRANGE$' in name)
    stop = symbols['PASCALMAIN']
    base = target.ram_base
    end = base + target.ram_bytes
    stack = struct.unpack_from('<I', payload)[0]
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    cpu.mem_map(target.flash_base, target.flash_bytes)
    cpu.mem_write(target.flash_base, payload)
    cpu.mem_map(base, target.ram_bytes)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    addresses = (0, base-2, base-1, base, base+1, base+2, end-152, end-150,
                 end-149, end-2, end-1, end, end+1, end+2, 0xFFFFFFFE, 0xFFFFFFFF)
    lengths = (0, 1, 2, 3, 149, 150, 151, 0xFFFF, 0x10000, 0x18000, 0x20000, 0x80000000, 0xFFFFFFFF)
    for address, length in product(addresses, lengths):
        cpu.reg_write(UC_ARM_REG_R0, address)
        cpu.reg_write(UC_ARM_REG_R1, length)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(entry | 1, stop, count=150)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == stack
        expected = address % 2 == 0 and base <= address < end and length <= end - address
        actual = cpu.reg_read(UC_ARM_REG_R0)
        assert actual == expected, (hex(address), length, actual, expected)
    return len(addresses) * len(lengths)


def arm_check(report, source):
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            built = apc.build(source, [], out, profile, target=name, libraries=LIBS)
            assert sha(out/(NAME+'.bin')) == built['sha256']
            target = TARGETS[name]
            symbols = {p[2]: int(p[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines() if len(p:=line.split()) == 3}
            addresses = [next(value for symbol, value in symbols.items() if symbol.endswith(f'_$$_ARTIM3CH{i}'))
                         for i in range(1, 5)]
            validate_addresses(target, addresses)
            expected = write_operations(addresses)
            values, execution = config.observe(out, target, expected, image_name=NAME, result_count=8)
            assert values == [2*COUNT]*4+addresses
            checks = [{'case': 'disabled', 'trace': expected, 'values': values, 'execution': execution}]
            for stream in STREAMS:
                expected = write_operations(addresses, active=stream)
                config.observe(out, target, expected, halt=True, image_name=NAME, result_count=8)
                checks.append({'case': f'active-stream-{stream}', 'trace': expected, 'halted': True})
            report['images'].append({'target': name, 'profile': profile, 'imageSha256': built['sha256'],
                                     'disasmSha256': sha(out/(NAME+'.disasm.txt')), 'staticRamBytes': built['staticRamBytes'],
                                     'flashBytes': built['flashBytes'], 'wordRangeCases': validate_word_range(out, target), 'checks': checks})


def negative(report):
    variants = [
        ('missing-address', '', 'DMA1_S4NDTR:=1;'),
        ('wrong-stream', 'var B:array[0..5] of Word;', 'DMA1_S4M0AR:=@B[0]; DMA1_S2NDTR:=1;'),
        ('wrong-index', 'var B:array[0..5] of Word;', 'DMA1_S4M0AR:=@B[1]; DMA1_S4NDTR:=1;'),
        ('nonzero-lower-bound', 'var B:array[1..6] of Word;', 'DMA1_S4M0AR:=@B[0]; DMA1_S4NDTR:=1;'),
        ('wrong-type', 'var B:array[0..5] of Byte;', 'DMA1_S4M0AR:=@B[0]; DMA1_S4NDTR:=1;'),
        ('oversize', 'var B:array[0..5] of Word;', 'DMA1_S4M0AR:=@B[0]; DMA1_S4NDTR:=7;'),
        ('dynamic', 'var B:array[0..5] of Word; C:Word;', 'DMA1_S4M0AR:=@B[0]; DMA1_S4NDTR:=C;'),
        ('zero', 'var B:array[0..5] of Word;', 'DMA1_S4M0AR:=@B[0]; DMA1_S4NDTR:=0;'),
        ('local', 'procedure P;var B:array[0..5] of Word;begin DMA1_S4M0AR:=@B[0]; DMA1_S4NDTR:=1;end;', 'P;'),
    ]
    for name, decls, body in variants:
        path = config.write(WORK/'negative'/f'{name}.mpas', f'program Negative; {decls} begin {body} end.\n')
        try:
            apc.build(path, [], WORK/'negative-out'/name, 'debug', target='STM32F401RC', libraries=LIBS)
        except CompatibilityError as exc:
            assert exc.code == 'MP037', str(exc)
            report['negative'].append({'case': name, 'diagnostic': str(exc)})
        else:
            raise AssertionError(name)


def main():
    global WORK
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=WORK)
    parser.add_argument('--report', type=Path, default=ROOT/'reports/dma1-buffers-validation.json')
    parser.add_argument('--probes-only', action='store_true', help='Run native and ARM probes without the archived import attempt')
    args = parser.parse_args()
    WORK = args.output.resolve()
    source = build_input()
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/investigate_native_uart1.py',
               ROOT/'tests/run_serial_reads.py', ROOT/'apc.py', ROOT/'libraries/stm32/MikroDMA1BuffersF401.pas',
               ROOT/'libraries/stm32/MikroDMA1ConfigF401.pas', *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(),
              'inputHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in (source, LEGACY)},
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}, 'images': [], 'negative': []}
    try:
        native_check(report, source)
        arm_check(report, source)
        negative(report)
        if not args.probes_only:
            with patch.object(serial, 'WORK', WORK/'project-attempt'):
                serial.project_attempt(report, extra_libraries=[config.LIBRARY, 'dma-buffers-f401', 'uart1-f401',
                                        'timer-input-f401', 'dma1-flags-f401', 'tim3-pins-f401', 'tim3-registers-f401', *LIBS],
                                       expected=(None, 347, 'Identifier not found "EN_DMA1_S4CR_bit"'))
            assert 'uTim3DMA401.mpas(347,3)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        args.report.write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'frontend rejections')


if __name__ == '__main__':
    main()
