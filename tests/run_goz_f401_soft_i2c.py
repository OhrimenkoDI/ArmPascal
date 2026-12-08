"""Build and validate the GozStend configuration that uses the software I2C driver."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import struct
import subprocess
from unittest.mock import patch

import apc
from compat.frontend import tokenize
from compat.project import read_source
from compat.project_scope import SourceScope
from compat.targets import TARGETS
import compare_targets as native
import run_delay_f401 as delay
import run_dma_config as config
import run_serial_reads as serial
from run_systick_legacy import sha
from run_unit_formal_names import LIBS
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, UC_PROT_EXEC, UC_PROT_READ
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR


ROOT = apc.ROOT
WORK = ROOT/'build/goz-f401-soft-i2c'
SNAPSHOT = ROOT/'legacy-snapshots/autonomy-20261206/GozStend'
LISTING = ROOT/'legacy-snapshots/listings-20261207/GozStend/F401.lst'
LIBRARIES = ['gpio-f401', 'nvic-f401', 'systick-f401', serial.LIBRARY,
             *LIBS, 'timer-tick-f401', 'delay-f401', 'integer-sqrt-f401']
PROBE = 'DelayMsF401Probe'


def check_startup(data, target, symbols):
    machine = native.machine(target)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(machine['cpuModel'])
    for base, size in machine['regions']:
        cpu.mem_map(base, size)
    for base, size in machine['ramRegions']:
        cpu.mem_write(base, b'\xA5'*size)
    cpu.mem_write(target.flash_base, data)
    cpu.mem_protect(target.flash_base, target.flash_bytes, UC_PROT_READ | UC_PROT_EXEC)
    stack, reset = struct.unpack_from('<II', data)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    entered = []

    def at_main(uc, pc, width, user):
        entered.append(pc)
        uc.emu_stop()

    main = symbols['PASCALMAIN']
    cpu.hook_add(UC_HOOK_CODE, at_main, begin=main, end=main)
    cpu.emu_start(reset, 0, count=200000)
    assert entered == [main]
    for suffix in ('_$$_UART1STRBUF', '_$$_UART1ENDBUF'):
        address = next(value for label, value in symbols.items() if label.endswith(suffix))
        assert bytes(cpu.mem_read(address, 1)) == b'\0'
    return {'reachedPascalMain': True, 'rxBufferIndicesZeroed': True}


def delay_checks(report):
    def probe(body, path):
        return config.write(path, f'''program {PROBE};
var Results: array[0..1] of DWord;
begin {body} Results[0]:=15; Results[1]:=$600D0099; while true do; end.
''')

    source = probe('Delay_ms(10); Delay_ms(0); Delay_ms(1001); Delay_1ms();', WORK/'probe'/f'{PROBE}.mpas')
    report['inputHashes'][source.relative_to(ROOT).as_posix()] = sha(source)
    native = LISTING.read_text(encoding='cp1251')
    line = native.index(';Dev1585.mpas, 502 ::')
    region = native[line:native.index(';Dev1585.mpas, 503 ::', line)]
    lo, hi = [int(re.search(rf'MOV{op}\s+R7, #(\d+)', region)[1]) for op in ('W', 'T')]
    assert hi*65536+lo == 279998
    report['nativeDelay10ms'] = {'listingSha256': sha(LISTING), 'iterations': hi*65536+lo}

    report['delayMsImages'] = []
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            target = TARGETS[name]
            out = WORK/'probe-out'/name/profile
            build = apc.build(source, [], out, profile, target=name, libraries=['delay-f401'])
            cases = []
            for hclk, config_bits in [(16000000, 0), (84000000, 8)]:
                clock = [('read', delay.RCC_CFGR, 4, config_bits)]
                if config_bits:
                    clock.append(('read', delay.RCC_PLL, 4, delay.PLL_84MHZ))
                active = [('read', delay.DEMCR, 4, 0x01000000), ('read', delay.CTRL, 4, 1)]
                ten = ((hclk+1)*10+999)//1000
                one = (hclk+1000)//1000
                second = hclk+1
                events = [*clock, *active, *delay.counts(0xFFFFFF00, 0xFFFFFF00+ten-1, 0xFFFFFF00+ten),
                          *clock, *active, *delay.counts(5, 5+second-1, 5+second, 7+second, 7+second+one),
                          *clock, *active, *delay.counts(29, 29+one-1, 29+one)]
                values, execution = config.observe(out, target, events, image_name=PROBE)
                assert values == [15]
                cases.append({'nominalHclkHz': hclk, 'trace': events, 'execution': execution})
            report['delayMsImages'].append({'target': name, 'profile': profile, 'imageSha256': build['sha256'],
                                           'disasmSha256': sha(out/(PROBE+'.disasm.txt')), 'cases': cases})
    report['delayRangeRejections'] = []
    for value in ('-1', '4294967296'):
        path = probe(f'Delay_ms({value});', WORK/'negative'/value/f'{PROBE}.mpas')
        report['inputHashes'][path.relative_to(ROOT).as_posix()] = sha(path)
        out = WORK/'negative-out'/value
        build = apc.build(path, [], out, 'debug', target='STM32F401RC', libraries=['delay-f401'])
        config.observe(out, TARGETS['STM32F401RC'], [], image_name=PROBE, halt=True)
        report['delayRangeRejections'].append({'value': value, 'imageSha256': build['sha256']})


def project_builds(report, *, work=None, libraries=LIBRARIES, startup_check=check_startup):
    work = WORK if work is None else work
    project = SNAPSHOT/'F401.mppar'
    cfg = serial.read_project(project)
    with patch.object(serial, 'WORK', work/'derivation'):
        original, derived, correction = serial.corrected_unit()
    listed = [SNAPSHOT/name.replace('\\', '/') for name in cfg['files'] if name.lower().endswith('.mpas')]
    excluded = SNAPSHOT/'uADXL345401.mpas'
    assert listed.count(excluded) == listed.count(original) == 1
    hard, _ = read_source(excluded)
    excluded_names = {export.token.text.lower() for export in SourceScope(hard, excluded, 'unit').exports()}
    keys = [token.text.lower() for token in tokenize(hard) if token.kind not in ('space','comment')]
    assert keys[-4:] == ['end', ';', 'end', '.'] and not {'initialization','finalization'}.intersection(keys)
    files = [derived if p == original else p for p in listed if p != excluded]
    for path in files:
        source, _ = read_source(path)
        identifiers = {token.text.lower() for token in tokenize(source) if token.kind == 'id'}
        assert not identifiers.intersection(excluded_names | {excluded.stem.lower()}), path
    main = read_source(files[0])[0]
    assert re.search(r'\bADXL34SottInit\s*\(\);', main)
    definitions = [SNAPSHOT/name.replace('\\', '/') for name in cfg['definesFiles']]
    dependencies = json.loads((ROOT/'reports/include-dependencies.json').read_bytes())['bindings']
    includes = [ROOT/path for path in dependencies.get('GozStend/F401.mppar', [])]
    for path in includes:
        serial.verify_snapshot(path)
    report['inputHashes'].update({path.relative_to(ROOT).as_posix(): sha(path)
                                  for path in (project, excluded, *files, *definitions)})
    report['configuration'] = {'mppar': project.relative_to(ROOT).as_posix(), 'target': cfg['target'],
                               'reloadCorrection': correction, 'excludedUnit': excluded.name,
                               'unreferencedPublicNames': sorted(excluded_names), 'hardwareTested': False}
    gnu = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    report['images'] = []
    for profile in ('debug', 'release'):
        def build(out):
            return apc.build(files[0], files[1:], out, profile, target=cfg['target'], legacy_cli_scope=True,
                             libraries=libraries, defines_files=definitions, include_dirs=includes)

        out = work/profile
        first = build(out)
        repeat = build(work/'repeat'/profile)
        assert first['sha256'] == repeat['sha256']
        elf = Path(first['elf'])
        stem = elf.stem
        data = (out/(stem+'.bin')).read_bytes()
        elf_header = elf.read_bytes()[:20]
        assert elf_header[:6] == b'\x7fELF\x01\x01' and struct.unpack_from('<H', elf_header, 18)[0] == 40
        assert sha(out/(stem+'.bin')) == first['sha256']
        decoded = out/'hex-roundtrip.bin'
        subprocess.run([str(gnu/'arm-none-eabi-objcopy.exe'), '-I', 'ihex', '-O', 'binary', str(out/(stem+'.hex')), str(decoded)],
                       check=True, capture_output=True)
        assert data == decoded.read_bytes()
        symbols = {parts[2]: int(parts[0], 16) for line in (out/(stem+'.symbols.txt')).read_text().splitlines()
                   if len(parts:=line.split()) == 3}
        assert all(any(name.endswith(suffix) for name in symbols) for suffix in
                   ('PASCALMAIN', '$$_ADXL34SOTTINIT', '$$_DEV1585REALTIME', '$$_USART1DMA2INIT'))
        bindings = first['interruptBindings']
        disassembly = (out/(stem+'.disasm.txt')).read_text(encoding='ascii')
        for binding in bindings:
            vector, = struct.unpack_from('<I', data, 4*binding['vectorIndex'])
            wrapper = f"APC_ENTRY_{binding['vectorIndex']}"
            assert vector == (symbols[wrapper] | 1)
            assembly = disassembly.split(f'<{wrapper}>:\n', 1)[1].split('\n\n', 1)[0]
            assert re.search(rf'\bbl\s+{symbols[binding["symbol"]]:x}\b', assembly), assembly
        startup = startup_check(data, TARGETS[cfg['target']], symbols)
        report['images'].append({'profile': profile, 'flashBytes': first['flashBytes'], 'staticRamBytes': first['staticRamBytes'],
                                 'files': {ext: {'path': (out/(stem+'.'+ext)).relative_to(ROOT).as_posix(),
                                                 'sha256': sha(out/(stem+'.'+ext))} for ext in ('elf','hex','bin','disasm.txt')},
                                 'runtimeUnits': {unit['id']: unit['sha256'] for unit in first['runtimeLibraries']},
                                 'interruptVectors': [binding['vectorIndex'] for binding in bindings],
                                 'repeatBinIdentical': True, 'emulatorStartup': startup})


def main():
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'inputHashes': {},
              'compilerSha256': sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
              'scriptSha256': sha(Path(__file__)), 'hardwareAccessed': False}
    try:
        serial.verify_snapshot(SNAPSHOT)
        delay_checks(report)
        with patch.object(serial, 'WORK', WORK/'full-manifest'):
            serial.project_attempt(report, extra_libraries=[*LIBS, 'timer-tick-f401', 'delay-f401', 'integer-sqrt-f401'],
                                   expected=(None, 45, 'Identifier not found "PE_I2C1_CR1_bit"'))
        assert 'uADXL345401.mpas(45,7)' in report['projectAttempt']['diagnostic']
        project_builds(report)
        serial.verify_snapshot(SNAPSHOT)
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/goz-f401-soft-i2c-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print('GozStend software I2C Debug and Release verified')


if __name__ == '__main__':
    main()
