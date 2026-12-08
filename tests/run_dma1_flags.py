"""Check named DMA1 flags, exact W1C transactions and the GozStend build frontier."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
from unittest.mock import patch

import apc
from compat.dma1_flags import CLEAR, LIBRARY, STATUS
from compat.frontend import CompatibilityError
from compat.targets import TARGETS
import compare_targets as native
from emulator_version import engine_info
import investigate_native_uart1 as bus
import run_dma_buffers as buffers
import run_dma_config as config
import run_record_strings as native_execution
import run_serial_reads as serial
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/dma1-flags'
NAME = 'DMA1FlagsProbe'
BASE = 0x40026000
LISTING = ROOT/'legacy-snapshots/listings-20261207/GozStend/F401.lst'
LISTING_MANIFEST = LISTING.parents[1]/'manifest.json'
HEADERS = ROOT/'build/f401-irq-audit'
HEADERS_HASHES = ROOT/'reports/f401-serial-requirements.json'


def reference():
    audit = json.loads(HEADERS_HASHES.read_bytes())['targets']
    headers = [HEADERS/'stm32f401xc.h', HEADERS/'stm32f401xe.h']
    for path, target in zip(headers, ('STM32F401CC', 'STM32F401RE')):
        assert sha(path) == audit[target]['headerSha256']

    def definitions(path):
        text = path.read_text(encoding='ascii')
        rows = {}
        for kind, field, bit in re.findall(r'#define DMA_(LISR|HISR|LIFCR|HIFCR)_([A-Z]+[0-7])_Pos\s+\((\d+)U\)', text):
            rows[f'{field.lower()}_dma1_{kind.lower()}_bit'] = (int(kind.startswith('H')), int(bit))
        return rows

    rows = definitions(headers[0])
    assert rows == definitions(headers[1]) == STATUS | CLEAR
    all_status = sorted(name for name in rows if name in STATUS)
    source = f'program {NAME};\nvar Results:array[0..1] of DWord;\nbegin\nResults[0]:=0;\n'
    for name in all_status:
        clear = 'c'+name.replace('isr_', 'ifcr_')
        source += f'{clear}:=0; if {name} then Inc(Results[0]); {clear}:=1; if not {name} then Inc(Results[0]);\n'
    source += 'Results[1]:=$600D0099;while true do;end.\n'
    return headers, rows, all_status, source


def original_aliases(rows):
    manifest = json.loads(LISTING_MANIFEST.read_bytes())['files']
    entry, = [item for item in manifest if ROOT/item['snapshot'] == LISTING]
    assert sha(LISTING) == entry['sha256']
    details = []
    text = LISTING.read_text(encoding='cp1251')
    for number, line in enumerate(text.splitlines(), 1):
        match = re.fullmatch(r'0x[\dA-Fa-f]+\s+0x([\dA-Fa-f]{8})\s+([A-Za-z0-9_]+)\+0\s*', line)
        if not match or match[2].lower() not in rows:
            continue
        name = match[2].lower()
        bank, bit = rows[name]
        register = BASE + 4*bank + (8 if name in CLEAR else 0)
        # MikroE prints 32-bit literals as the low halfword followed by the high.
        printed = match[1]
        alias = int(printed[4:]+printed[:4], 16)
        assert alias == config.alias(register, bit), (line, register, bit)
        details.append({'name': name, 'line': number, 'register': register, 'bit': bit, 'bitBandAlias': alias})
    assert len({row['name'] for row in details}) == 24
    return details


def native_check(report, source, order, rows):
    # Native clear values are compared as CPU bus writes. Only the owned
    # implementation's separate model asserts the device W1C effect.
    target = TARGETS['STM32F401RC']
    native.WORK = WORK/'native'
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, [])
    image = out/(NAME+'.bin')
    gnu = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    dump = out/(NAME+'.disasm.txt')
    invocation = [str(gnu/'arm-none-eabi-objdump.exe'), '-D', '-b', 'binary', '-marm', '-Mforce-thumb', str(image)]
    dump.write_bytes(subprocess.check_output(invocation, cwd=out))

    def run():
        return native_execution.native_values(out, built, target, compiler, NAME, 1, config.MARKER)

    values, trace, _, _ = bus.trace_uart(run, native_execution, {})
    assert values == [len(order)], values
    expected = []
    for name in order:
        bank, bit = rows[name]
        status = config.alias(BASE+4*bank, bit)
        clear = config.alias(BASE+8+4*bank, bit)
        expected.extend([['write', clear, 4, 0], ['read', status, 4, 0],
                         ['write', clear, 4, 1], ['read', status, 4, 0]])
    assert trace == expected
    report['native'] = {'compilerSha256': sha(compiler/'mPARM.exe'), 'command': built['command'], 'disassembler': invocation,
                        'binSha256': sha(image), 'listingSha256': sha(out/(NAME+'.lst')), 'disasmSha256': sha(dump),
                        'values': values, 'trace': trace}


def arm_check(report, source, order, rows):
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            built = apc.build(source, [], out, profile, target=name, libraries=[LIBRARY])
            assert sha(out/(NAME+'.bin')) == built['sha256']
            checks = []
            for initial in (0x0F7D0F7D, 0xC0828241, 0):
                flags = [initial, initial]
                expected, count = [], 0
                for flag in order:
                    bank, bit = rows[flag]
                    addr, mask = BASE+4*bank, 1 << bit
                    expected.append(('read', addr, 4, flags[bank]))
                    count += bool(flags[bank] & mask)
                    expected.append(('write', addr+8, 4, mask))
                    flags[bank] &= ~mask
                    expected.append(('read', addr, 4, flags[bank]))
                    count += 1
                values, stats = config.observe(out, TARGETS[name], expected, image_name=NAME)
                assert values == [count], values
                checks.append({'seed': initial, 'values': values, 'trace': expected, 'execution': stats})
            report['images'].append({'target': name, 'profile': profile, 'imageSha256': built['sha256'],
                                     'disasmSha256': sha(out/(NAME+'.disasm.txt')), 'staticRamBytes': built['staticRamBytes'],
                                     'flashBytes': built['flashBytes'], 'scenarios': checks})


def negative(report):
    for name, body in [('write-status', 'TCIF7_DMA1_HISR_bit:=1;'), ('read-clear', 'if CTCIF7_DMA1_HIFCR_bit then X:=1;'),
                       ('dynamic-clear', 'CTCIF7_DMA1_HIFCR_bit:=X;'), ('address', 'X:=DWord(@TCIF7_DMA1_HISR_bit);')]:
        path = config.write(WORK/'negative'/f'{name}.mpas', f'program Negative;var X:DWord;begin {body} end.\n')
        try:
            apc.build(path, [], WORK/'negative-output'/name, 'debug', target='STM32F401RC', libraries=[LIBRARY])
        except CompatibilityError as exc:
            assert exc.code == 'MP033', str(exc)
            report['negative'].append({'case': name, 'diagnostic': str(exc)})
        else:
            raise AssertionError(name)


def main():
    headers, rows, order, text = reference()
    source = config.write(WORK/'inputs'/(NAME+'.mpas'), text)
    tracked = [Path(__file__), ROOT/'tests/run_dma_config.py', ROOT/'tests/investigate_native_uart1.py',
               ROOT/'tests/run_serial_reads.py', ROOT/'apc.py', ROOT/'libraries/stm32/MikroDMA1FlagsF401.pas',
               *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'), 'emulator': engine_info(),
              'inputHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in (source, LISTING, LISTING_MANIFEST, *headers)},
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked}, 'images': [], 'negative': []}
    try:
        report['savedListingAliases'] = original_aliases(rows)
        native_check(report, source, order, rows)
        arm_check(report, source, order, rows)
        negative(report)
        with patch.object(serial, 'WORK', WORK/'project-attempt'):
            serial.project_attempt(report, extra_libraries=[config.LIBRARY, buffers.LIBRARY, 'uart1-f401', 'timer-input-f401', LIBRARY],
                                   expected=(None, 181, 'Identifier not found "RCC_APB1ENR"'))
        assert 'uTim3DMA401.mpas(181,3)' in report['projectAttempt']['diagnostic']
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/dma1-flags-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(len(report['images']), 'images passed', len(report['negative']), 'frontend rejections')


if __name__ == '__main__':
    main()
