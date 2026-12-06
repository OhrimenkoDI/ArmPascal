"""Compile and execute compatibility probes on Cortex-M; never flash hardware."""
from pathlib import Path
import hashlib
import json
import math
import re
import struct
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'tmp/testdeps'))
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_XPSR
import apc
from compat.frontend import CompatibilityError


def emulate(output, name):
    image = (output/(name+'.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0], 16) for line in (output/(name+'.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    def sym(fragment):
        values = [value for key, value in symbols.items() if fragment in key and not key.endswith('$indirect')]
        assert len(values) == 1, (fragment, values)
        return values[0]
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    for address, size in [(0x08000000, 0x10000), (0x20000000, 0x2000),
                          (0x40021000, 0x1000), (0xE000E000, 0x2000)]:
        cpu.mem_map(address, size)
    cpu.mem_write(0x08000000, image)
    cpu.mem_write(0x20000000, b'\xa5'*0x2000)
    cpu.mem_write(0x40021034, struct.pack('<I', 0xABCD1234))
    reads = []
    def hook(uc, access, address, size, value, user):
        if address == 0x40021034: reads.append(size)
    cpu.hook_add(UC_HOOK_MEM_READ, hook)
    sp, reset = struct.unpack('<II', image[:8])
    cpu.reg_write(UC_ARM_REG_SP, sp)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    stop = sym('_$$_PROBEDONE')
    cpu.emu_start(reset, stop, count=500000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop, 'Program did not reach ProbeDone'
    return cpu, sym, reads


def verify_legacy_fixtures():
    manifest = json.loads((ROOT/'tests/fixtures/legacy/manifest.json').read_text(encoding='utf-8'))
    for item in manifest:
        copied = ROOT/'tests/fixtures/legacy'/item['file']
        assert hashlib.sha256(copied.read_bytes()).hexdigest() == item['sha256'], copied
    return manifest


def main():
    report_file = ROOT/'reports/compat-tests.json'
    report = {'status': 'running', 'hardwareTested': False, 'profiles': {},
              'limitations': ['Integer-only source adapter, not full mikroPascal compatibility',
                              'H743 peripheral/cache/DMA behaviour not emulated']}
    try:
        suite = unittest.defaultTestLoader.discover(str(ROOT/'tests'), pattern='test_*.py')
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        assert result.wasSuccessful(), 'Frontend tests failed'
        report['frontendTests'] = result.testsRun
        verify_legacy_fixtures()
        legacy = ROOT/'tests/fixtures/legacy/uCRSFDecodeLUT.mpas'
        source_text = legacy.read_bytes().decode('cp1251')
        table_text = source_text.split('= (', 1)[1].split(');', 1)[0]
        expected = [int(x) for x in re.findall(r'\d+', table_text)]
        assert len(expected) == 2048
        for profile in ['debug', 'release']:
            output = ROOT/'build'/('compat-'+profile)
            apc.build(ROOT/'tests/fixtures/CompatProbe.mpas', [legacy], output, profile)
            cpu, sym, _ = emulate(output, 'CompatProbe')
            values = list(struct.unpack('<16I', cpu.mem_read(sym('_$$_RESULTS'), 64)))
            assert values[:4] == [0x78, 0x56, 0x34, 0x12], values
            assert values[4:9] == [1, 2, 4, 2, 4], values
            assert values[9] == 512, values
            assert values[10] == 0xCBF43926, values
            assert values[11] == 0x600D0001, values
            actual = list(struct.unpack('<2048H', cpu.mem_read(sym('_$$_CRSFTODATA10LUT'), 4096)))
            assert actual == expected, 'Legacy LUT changed after translation/ARM execution'
            assert values[12] == sum(i*v for i, v in enumerate(expected)) & 0xFFFFFFFF
            regression = ROOT/'build'/('regressions-'+profile)
            module = apc.backend()
            cfg = {'root': ROOT, 'name': 'RegressionProbe', 'source': ROOT/'tests/fixtures/RegressionProbe.pp',
                   'output': regression, 'compiler': ROOT/'fpc-arm/source/compiler/ppcrossarm.exe',
                   'rtl': ROOT/'fpc-arm/source/rtl/units/arm-embedded', 'board': ROOT/'fpc-arm/board',
                   'unitPaths': []}
            module.build(cfg, profile)
            cpu, sym, reads = emulate(regression, 'RegressionProbe')
            assert reads == [4], f'Expected one 32-bit MMIO read, observed {reads}'
            assert struct.unpack('<H', cpu.mem_read(sym('narrow_result'), 2))[0] == 0x1234
            assert struct.unpack('<I', cpu.mem_read(sym('delta_result'), 4))[0] == 512
            seconds = struct.unpack('<f', cpu.mem_read(sym('seconds_result'), 4))[0]
            assert math.isclose(seconds, 0.01, abs_tol=1e-8), seconds
            report['profiles'][profile] = {'status': 'passed', 'legacyLutEntries': 2048,
                'integerBytes': values[:4], 'typeSizes': values[4:9], 'wrapDelta': values[9],
                'crc32': hex(values[10]), 'mmioReadWidths': reads, 'elapsedSeconds': seconds}
        # A compiler error must point at the original .mpas file, column included.
        bad = ROOT/'build/diagnostic-input/BadProbe.mpas'
        bad.parent.mkdir(parents=True, exist_ok=True)
        text = 'program BadProbe;\r\nbegin\r\n  MissingName := 0;\r\nend.\r\n'
        bad.write_bytes(text.encode('ascii'))
        try:
            apc.build(bad, [], ROOT/'build/diagnostic-output', 'debug')
        except RuntimeError as exc:
            assert str(bad)+'(3,3)' in str(exc), str(exc)
        else: raise AssertionError('Expected undefined identifier diagnostic')
        assert not (ROOT/'build/diagnostic-output/build-result.json').exists()
        # Fail closed even when a previous successful image exists.
        stale = ROOT/'build/compat-debug/build-result.json'
        assert stale.exists()
        try:
            apc.build(legacy, [], ROOT/'build/compat-debug', 'debug')
        except ValueError as exc:
            assert 'expected program' in str(exc)
        else: raise AssertionError('Unit was accepted as an executable program')
        assert not stale.exists(), 'Failed input left a success marker'
        report['staleBuildMarkerRejection'] = 'passed'
        # Test deliberate rejection against full, byte-identical real legacy modules.
        rejected = {}
        for filename, code in [('uTicks.mpas', 'MP006'), ('uCRC32.mpas', 'MP001')]:
            from compat.frontend import translate
            from compat.project import read_source
            path = ROOT/'tests/fixtures/legacy'/filename
            try: translate(read_source(path)[0], str(path))
            except CompatibilityError as exc:
                assert exc.code == code, str(exc)
                rejected[filename] = {'code': code, 'line': exc.line}
            else: raise AssertionError('Unsupported real module was accepted')
        verify_legacy_fixtures()
        report['rejectedUnsupportedModules'] = rejected
        report['sourceDiagnostics'] = 'passed'
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)
        raise
    finally:
        report_file.parent.mkdir(parents=True, exist_ok=True)
        report_file.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__': main()
