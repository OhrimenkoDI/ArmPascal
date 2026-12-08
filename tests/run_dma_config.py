"""Exercise the actual GozStend DMA config statements on ARM with a modeled bus."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import struct
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError
from compat.project import read_source
from compat.targets import TARGETS
from emulator_version import engine_info
import run_record_layout as layout
import run_serial_reads as serial_reads
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ


ROOT = apc.ROOT
WORK = ROOT/'build/dma-config'
SNAPSHOT = ROOT/'legacy-snapshots/autonomy-20261206/GozStend/uUSART1DMA2p401.mpas'
AUDIT = ROOT/'reports/f401-serial-requirements.json'
LIBRARY = 'dma-config-f401'
RCC = 0x40023830
CR5, CR7 = 0x40026488, 0x400264B8
MARKER = 0x600D0099


def alias(address, bit):
    return 0x42000000 + (address - 0x40000000)*32 + 4*bit


def extract_config():
    text, _ = read_source(SNAPSHOT)
    start = text.index('RCC_AHB1ENR.DMA2EN := 1;')
    end = text.index('Local_DMAT_USART1_CR3_bit :=1;', start)
    body = text[start:end]
    assignments = re.findall(r'^\s*(\w+_DMA2_S[57](?:CR|FCR)_bit)\s*:=\s*([01]);', body, re.M | re.I)
    assert len(assignments) == 40 and len({name.lower() for name, _ in assignments}) == 40, assignments
    body = re.sub(r'^\s*Local_CTCIF[57]_bit\s*:=\s*1;', '', body, flags=re.M)
    # Keep only the exact ASCII statements; prior sbit W1C coverage is separate.
    statements = [line.split('//', 1)[0].strip() for line in body.splitlines()]
    assert sum('while (EN_' in s for s in statements) == 2
    return '\n'.join(s for s in statements if s), assignments


def oracle(statements, delay, *, stale=(0x400, 0x40)):
    regs = {CR7: stale[0], CR5: stale[1], CR7+20: 4, CR5+20: 4}
    events = [('write', alias(RCC, 22), 4, 1), ('dsb',)]
    if delay:
        regs[CR7] |= 1
        events.append(('write', alias(CR7, 0), 4, 0))
        events.extend([('read', CR7, 4, regs[CR7])] * delay)
        regs[CR7] &= ~1
        events.append(('read', CR7, 4, regs[CR7]))
    for address in (CR7, CR5):
        events.extend([('read', address, 4, regs[address]), ('write', address, 4, 0)])
        regs[address] = 0
    events.extend([('read', CR7, 4, 0), ('read', CR5, 4, 0)])
    cmsis = json.loads(AUDIT.read_bytes())['targets']['STM32F401CC']
    bit_defs = {row['name'].lower(): row for row in cmsis['namedBits']}
    for name, value in [*statements, ('CIRC_DMA2_S5CR_bit', '1')]:
        info = bit_defs[name.lower()]
        address = CR7 if '_S7' in info['register'] else CR5
        bit = info['bit']
        register = address + 20 if 'FCR' in info['register'] else address
        assert alias(register, bit) == info['bitBandAlias']
        events.extend([('read', address, 4, regs[address]), ('write', info['bitBandAlias'], 4, int(value))])
        regs[register] = (regs[register] & ~(1 << bit)) | (int(value) << bit)
    for address in (CR7, CR5):
        events.extend([('read', address, 4, regs[address]), ('write', address+8, 4, 0x40011004)])
        regs[address+8] = 0x40011004
    return events, regs


def observe(out, target, events, *, halt=False, image_name='DMAConfigProbe', result_count=1):
    index = 0
    original = layout.Uc
    symbols = {p[2]: int(p[0], 16) for line in (out/(image_name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split()) == 3}
    barriers = {address for name, address in symbols.items() if name in {
        'MIKRODMACONFIGF401_$$_COMPLETECLOCKENABLE', 'MIKRODMABUFFERSF401_$$_COMPLETESTREAMSETUP',
        'MIKROUART1F401_$$_COMPLETECLOCKENABLE', 'MIKROTIMERINPUTSF401_$$_COMPLETECLOCKENABLE',
        'MIKROTIM3PINSF401_$$_COMPLETECLOCKENABLE', 'MIKRODMA1CONFIGF401_$$_COMPLETECLOCKENABLE',
        'MIKRODMA1STARTF401_$$_COMPLETEDMA1START', 'MIKROTIMERTICKF401_$$_COMPLETECLOCKENABLE',
        'MIKRODELAYF401_$$_COMPLETEDWTENABLE', 'MIKROI2C1F401_$$_COMPLETECLOCKENABLE'}}
    halted = []

    def factory(*args):
        cpu = original(*args)

        def peripheral(uc, access, address, width, value, user):
            nonlocal index
            assert index < len(events), ('unexpected MMIO', address)
            expected = events[index]
            operation = 'read' if access == UC_MEM_READ else 'write'
            assert expected[:3] == (operation, address, width), (expected, operation, hex(address), width)
            if operation == 'read':
                uc.mem_write(address, struct.pack('<I', expected[3]))
            else:
                assert value == expected[3], (expected, value)
            index += 1

        def instruction(uc, pc, width, user):
            nonlocal index
            if pc in barriers:
                assert width == 4 and bytes(uc.mem_read(pc, width)) == b'\xbf\xf3\x4f\x8f'
                assert events[index] == ('dsb',)
                index += 1
            if pc == symbols['_haltproc']:
                assert halt and index == len(events), (halt, index, events)
                halted.append(True)
                uc.emu_stop()

        run = cpu.emu_start

        def start(*args, **kwargs):
            cpu.mem_map(0x42000000, 0x1000000)
            if any(len(event) > 1 and 0xE000E100 <= event[1] < 0xE000E180 for event in events):
                cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, peripheral, begin=0xE000E100, end=0xE000E17F)
            if any(len(event) > 1 and event[1] == 0xE000EDFC for event in events):
                cpu.mem_map(0xE0001000, 0x1000)
                cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, peripheral, begin=0xE000EDFC, end=0xE000EDFF)
                cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, peripheral, begin=0xE0001000, end=0xE0001007)
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, peripheral, begin=0x40000000, end=0x5FFFFFFF)
            cpu.hook_add(UC_HOOK_CODE, instruction)
            return run(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(layout, 'Uc', factory):
        try:
            result = layout.observe(out, image_name, result_count, MARKER, target)
        except AssertionError as exc:
            if not halted or not exc.args or exc.args[0][-1] != 'did not finish':
                raise
            result = None
    assert index == len(events) and bool(halted) == halt, (index, len(events), halt)
    return result


def write(path, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(source.replace('\n', '\r\n').encode('ascii'))
    return path


def positive(report):
    body, values = extract_config()
    for delay in (0, 3):
        init = 'EN_DMA2_S7CR_bit := 0; while (EN_DMA2_S7CR_bit = 1) do nop;'
        source_body = body.replace('RCC_AHB1ENR.DMA2EN := 1;', 'RCC_AHB1ENR.DMA2EN := 1;\n'+init) if delay else body
        source = write(WORK/f'inputs-{delay}/DMAConfigProbe.mpas', 'program DMAConfigProbe;\nvar Results: array[0..1] of DWord;\nbegin\n'+
                       source_body+'\nCIRC_DMA2_S5CR_bit := 1;\nDMA2_S7PAR := @USART1_DR;\nDMA2_S5PAR := @USART1_DR;\n'
                       'Results[0] := 72; Results[1] := $600D0099; while true do; end.\n')
        report['inputHashes'][source.relative_to(ROOT).as_posix()] = sha(source)
        events, registers = oracle(values, delay)
        assert registers == {CR5: 0x08030510, CR7: 0x08030450, CR5+20: 0, CR7+20: 0,
                             CR5+8: 0x40011004, CR7+8: 0x40011004}, registers
        for target in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
            for profile in ('debug', 'release'):
                out = WORK/target/str(delay)/profile
                build = apc.build(source, [], out, profile, target=target, libraries=[LIBRARY, serial_reads.LIBRARY])
                assert sha(out/'DMAConfigProbe.bin') == build['sha256']
                actual, stats = observe(out, TARGETS[target], events)
                assert actual == [72]
                row = {'target': target, 'profile': profile, 'pollsWhileActive': delay, 'imageSha256': build['sha256'],
                       'modeledRegistersAfterTrace': registers, 'trace': events, 'execution': stats,
                       'flashBytes': build['flashBytes'], 'staticRamBytes': build['staticRamBytes']}
                if not delay:
                    active_events = [*events[:2], ('read', CR7, 4, 1)]
                    observe(out, TARGETS[target], active_events, halt=True)
                    row['activeFullWriteRejectedAfter'] = active_events
                report['images'].append(row)


def negative(report):
    for case, statement, expected in (
            ('enable', 'EN_DMA2_S7CR_bit := 1;', 'requires a validated address'),
            ('whole', 'DMA2_S5CR := 1;', 'only supports zero'),
            ('clock-disable', 'RCC_AHB1ENR.DMA2EN := 0;', 'requires an ownership and idle check'),
            ('not-direct', 'DMDIS_DMA2_S7FCR_bit := 1;', 'outside the supported DMA direct-mode'),
            ('wrong-flow', 'PFCTRL_DMA2_S7CR_bit := 1;', 'outside the supported DMA direct-mode'),
            ('wrong-peripheral', 'DMA2_S7PAR := @X;', 'only support a direct assignment of @USART1_DR'),
            ('unknown-buffer', 'DMA2_S5M0AR := @X;', 'requires a validated buffer and transfer count'),
            ('address', 'X := DWord(@DMA2_S5CR);', 'Qualified or addressed'),
            ('arithmetic', 'X := EN_DMA2_S5CR_bit + 1;', 'Stream EN reads require'),
            ('raw-poll-storage', 'APCDMA2S7Control := 0;', 'reserved for validated polling'),
            ('bit-var', 'MINC_DMA2_S7CR_bit := X;', 'require a single 0 or 1 literal')):
        source = write(WORK/'negative'/f'{case}.mpas', f'program Negative; var X: DWord; begin {statement} end.\n')
        out = WORK/'negative'/case
        try:
            apc.build(source, [], out, 'debug', target='STM32F401CC', libraries=[LIBRARY])
        except CompatibilityError as exc:
            assert exc.code == 'MP030' and expected in exc.message, str(exc)
            assert not (out/'build-result.json').exists()
            report['negative'].append({'case': case, 'diagnostic': str(exc)})
        else:
            raise AssertionError(case)


def regression_and_project(report):
    baseline = ROOT/'reports/serial-reads-validation.json'
    old = json.loads(baseline.read_bytes())
    current = {'images': [], 'inputHashes': {}}
    with patch.object(serial_reads, 'WORK', WORK/'serial-regression'):
        serial_reads.positive(current)
    assert old['images'] == current['images']
    report['serialRegression'] = {'baselineReportSha256': sha(baseline), 'imagesUnchanged': len(current['images']),
                                  'scenariosRepeated': sum(len(row['scenarios']) for row in current['images'])}
    with patch.object(serial_reads, 'WORK', WORK/'project-attempt'):
        serial_reads.project_attempt(report, extra_libraries=[LIBRARY], expected=('MP030', 223, 'validated buffer'))


def main():
    global WORK
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=WORK)
    parser.add_argument('--report', type=Path, default=ROOT/'reports/dma-config-validation.json')
    parser.add_argument('--probes-only', action='store_true', help='Run DMA tests without the archived import attempt')
    args = parser.parse_args()
    WORK = args.output.resolve()
    tracked = [Path(__file__), ROOT/'tests/run_record_layout.py', ROOT/'tests/run_serial_reads.py',
               ROOT/'libraries/stm32/MikroDMAConfigF401.pas', ROOT/'libraries/stm32/MikroSerialReadsF401.pas',
               ROOT/'apc.py', *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(),
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked},
              'inputHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in [SNAPSHOT, AUDIT]},
              'images': [], 'negative': []}
    try:
        positive(report)
        negative(report)
        if not args.probes_only:
            regression_and_project(report)
        assert all(sha(ROOT/p) == h for p, h in report['inputHashes'].items())
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        args.report.write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'frontend rejections')


if __name__ == '__main__':
    main()
