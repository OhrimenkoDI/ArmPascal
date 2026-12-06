"""Differential ARM execution against measured MikroE type results."""
from pathlib import Path
import hashlib
import json
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'tmp/testdeps'))
import apc
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR


def main():
    source = ROOT/'tests/fixtures/TypeProbe.mpas'
    reference = json.loads((ROOT/'reports/type-oracle.json').read_text())
    assert reference['status'] == 'passed'
    assert len(reference['values']) == 55
    assert hashlib.sha256(source.read_bytes()).hexdigest() == reference['probeSha256'], 'Refresh the native oracle for this probe'
    # Keep discovered differences visible. They are NOT compatibility passes.
    known_differences = {
        41: {'mikroPascal': 0xFFFFFFFD, 'armPascal': 0,
             'reason': 'Noncanonical Boolean memory value 2: legacy bitwise NOT versus logical NOT; outside compatibility contract'},
        54: {'mikroPascal': 0, 'armPascal': 0x12345678,
             'reason': '64-bit SHR 32 must preserve the high word; do not reproduce the observed legacy wrong result'},
    }
    report = {'status': 'running', 'hardwareTested': False, 'profiles': {},
              'compilerReferenceSha256': reference['compilerSha256'],
              'knownDifferences': known_differences,
              'probeSha256': reference['probeSha256']}
    try:
        for profile in ['debug', 'release']:
            output = ROOT/'build'/('types-'+profile)
            apc.build(source, [], output, profile)
            symbols = [int(p[0], 16) for line in (output/'TypeProbe.symbols.txt').read_text().splitlines()
                       if len(p := line.split()) == 3 and p[2].endswith('_$$_RESULTS')]
            assert len(symbols) == 1, symbols
            address = symbols[0]
            cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
            for base, size in [(0x08000000, 0x10000), (0x20000000, 0x2000),
                               (0x40021000, 0x1000), (0xE000E000, 0x2000)]:
                cpu.mem_map(base, size)
            image = (output/'TypeProbe.bin').read_bytes()
            cpu.mem_write(0x08000000, image)
            cpu.mem_write(0x20000000, b'\xa5'*0x2000)
            sp, reset = struct.unpack('<II', image[:8])
            cpu.reg_write(UC_ARM_REG_SP, sp)
            cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
            done = []
            def observe(uc, access, addr, size, value, user):
                if addr == address+55*4 and value == 0x600D0002:
                    done.append(True)
                    uc.emu_stop()
            cpu.hook_add(UC_HOOK_MEM_WRITE, observe)
            cpu.emu_start(reset, 0, count=500000)
            assert done, 'Type probe did not complete'
            values = list(struct.unpack('<55I', cpu.mem_read(address, 55*4)))
            differences = [{'index': i, 'mikroPascal': a, 'armPascal': b}
                           for i, (a, b) in enumerate(zip(reference['values'], values)) if a != b]
            expected_differences = [{'index': i, 'mikroPascal': d['mikroPascal'], 'armPascal': d['armPascal']}
                                    for i, d in known_differences.items()]
            assert differences == expected_differences, differences
            report['profiles'][profile] = {'status': 'passed', 'matchingChecks': len(values)-len(differences),
                                          'documentedDifferences': differences, 'values': values}
            print(profile, '53 matching checks; 2 documented difference regressions passed')
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)
        raise
    finally:
        (ROOT/'reports/type-tests.json').write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__': main()
