"""Recheck TypeProbe in isolated directories, keeping previous evidence intact."""
from dataclasses import replace
from datetime import datetime
import hashlib
import json
import re
import struct
import sys
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
from arm_emulator import execute_target
from compat.targets import get_target
from compat import armbuild
from check_compiler_matrix import CPUS

BASE = ROOT/'build/type-matrix-current'
FIXTURE = ROOT/'tests/fixtures/TypeProbe.mpas'
NAME = FIXTURE.stem
COMPILER = ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def execute(out, target):
    return execute_target(out, NAME, 55, 0x600D0002, target)


def stamp(data, symbols, flash_base):
    """Locate only the date field in __fpc_ident, never arbitrary matching bytes."""
    address = symbols['__fpc_ident']
    start = symbols['_etext'] - flash_base + address - symbols['_data']
    if not (symbols['_data'] <= address < symbols['_edata'] and 0 <= start < len(data)):
        raise ValueError('FPC identification lies outside the data image')
    match = re.compile(rb'FPC \d+\.\d+\.\d+ \[(\d{4}/\d{2}/\d{2})\] for arm - embedded').match(data, start)
    if not match or match.end()-start > symbols['_edata']-address:
        raise ValueError('Missing or truncated __fpc_ident')
    date = match[1].decode('ascii')
    datetime.strptime(date, '%Y/%m/%d')
    return match.start(1), date


def image(out, target):
    data = (out/'TypeProbe.bin').read_bytes()
    symbols = {parts[2]: int(parts[0], 16)
               for line in (out/'TypeProbe.symbols.txt').read_text('ascii').splitlines()
               if len(parts := line.split()) == 3}
    position, date = stamp(data, symbols, target.flash_base)
    return data, position, date


def compare(current, previous_sha, previous_date):
    data, pos, date = current
    if hashlib.sha256(data).hexdigest() == previous_sha:
        return 'identical'
    # Test the known date of the archived compiler without changing the image.
    datetime.strptime(previous_date, '%Y/%m/%d')
    normalized = data[:pos] + previous_date.encode('ascii') + data[pos+10:]
    if date != previous_date and hashlib.sha256(normalized).hexdigest() == previous_sha:
        return 'compiler-date-only'
    return 'other-differences'


def historical_control(target, profile, expected, archived, old_date):
    # Recreate the BSS-only reset path of 442fe34 for offline comparison.
    # This generic M7 control is not a board image. Keep IRQ validation enabled.
    generate = armbuild.board_sources

    def bss_only(t, **kwargs):
        assert t.name == 'STM32H743VI'
        return generate(replace(t, name='GenericM7Control'), **kwargs)

    out = BASE/'bss-only-control'/profile
    with patch.object(armbuild, 'board_sources', bss_only):
        built = apc.build(FIXTURE, [], out, profile, target=target.name)
    values, stats = execute(out, target)
    assert values == expected
    data, pos, date = image(out, target)
    assert hashlib.sha256(data).hexdigest() == built['sha256']
    # Compare in memory only. Do not write or execute a reconstructed archive.
    candidate = bytearray(data)
    for irq in target.reserved_irqs:
        offset = (16+irq)*4
        assert candidate[offset:offset+4] == bytes(4)
        candidate[offset:offset+4] = data[8:12]
    candidate[pos:pos+10] = old_date.encode('ascii')
    digest = hashlib.sha256(candidate).hexdigest()
    return dict(controlSha256=built['sha256'], controlChecks=len(values),
                controlInstructions=stats['executedInstructions'], currentDate=date,
                archiveDate=old_date, historicalDigest=digest, matchesArchive=digest == archived['sha256'],
                irqSlots=list(target.reserved_irqs))


def run_case(target, profile, fpu, expected, baseline):
    out = BASE/'images'/target.name/profile/fpu
    built = apc.build(FIXTURE, [], out, profile, target=target.name, fpu=fpu)
    assert built['compilerSha256'] == sha(COMPILER)
    assert built['rtlCompilerSha256'] == built['compilerSha256'] and built['rtlFingerprint']
    current = image(out, target)
    data, position, date = current
    digest = hashlib.sha256(data).hexdigest()
    assert digest == built['sha256'] and len(data) == built['flashBytes']
    assert struct.unpack_from('<I', data)[0] == target.stack_top
    values, stats = execute(out, target)
    assert values == expected, (target.name, profile, fpu, values)
    code = (out/'TypeProbe.disasm.txt').read_text('ascii')
    assert built['fpu'] == ('SOFT' if fpu == 'soft' else target.hardware_fpu)
    assert ('vadd.f32' in code) == (built['fpu'] != 'SOFT')
    if target.name.startswith('STM32H7'):
        assert re.search(r'\bstrd\s+r2, r3, \[r0\], #8', code)
        if fpu == 'soft':
            assert '<float32_add>' in code and '<float32_mul>' in code
        else:
            assert 'vmul.f32' in code
    row = dict(target=target.name, profile=profile, request=fpu, fpu=built['fpu'],
               binSha256=digest, compilerDate=date, dateOffset=position,
               compilerVersion=built['compilerVersion'], rtlFingerprint=built['rtlFingerprint'],
               rtlCompilerSha256=built['rtlCompilerSha256'],
               flash=len(data), staticRam=built['staticRamBytes'], model=stats['cpuModel'],
               instructions=stats['executedInstructions'], stack=stats['observedStackBytes'],
               checks=len(values), vadd=code.count('vadd.f32'))
    if fpu == 'auto':
        folder = ROOT/'build/target-tests'/target.name/profile/NAME
        recorded = next(r for r in baseline['cpuProbes'][target.name]
                        if r['directory'] == folder.relative_to(ROOT).as_posix())
        # Confirmed in __fpc_ident of all 20 snapshots in the December 13 matrix.
        old_date = '2026/12/09'
        row.update(previousSha256=recorded['binSha256'], previousDate=old_date,
                   comparison=compare(current, recorded['binSha256'], old_date))
        if target.hardware_fpu == 'FPV4_S16':
            # Verify BOTH hashes. The startup fix must not silently disappear,
            # and no further binary change is covered by this transition.
            transitions = read(ROOT/'tests/fixtures/fpv4-type-transitions.json')
            approved, = [t for t in transitions if (t['target'], t['profile']) == (target.name, profile)]
            assert row['previousSha256'] == approved['previousSha256']
            # The approved image carries the 10 December compiler date.
            # Only the ten date bytes inside __fpc_ident may differ.
            row['startupComparison'] = compare(current, approved['binSha256'], '2026/12/10')
            assert row['startupComparison'] != 'other-differences', (target.name, profile, digest)
            row['comparison'] = 'verified-fpv4-startup'
    return row


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    oracle = read(ROOT/'reports/type-oracle.json')
    archive = read(ROOT/'reports/target-tests-20261209-f405rg.json')
    baseline = read(ROOT/'reports/compiler-matrix-20261213.json')
    assert oracle['status'] == 'passed'
    assert sha(FIXTURE) == oracle['probeSha256'] == archive['sourceSha256'][FIXTURE.name]
    expected = list(oracle['values'])
    assert len(expected) == 55 and (expected[41], expected[54]) == (0xfffffffd, 0)
    # Documented divergences: noncanonical Boolean and a 64-bit right shift.
    expected[41], expected[54] = 0, 0x12345678
    report = dict(compilerSha256=sha(COMPILER), sourceSha256=sha(FIXTURE),
                  hardwareTested=False, expected=expected, nativeDifferences=[41,54],
                  images=[], historicalControl={})
    for cpu in CPUS:
        target = get_target(cpu)
        for profile in ('debug', 'release'):
            auto = run_case(target, profile, 'auto', expected, baseline)
            report['images'].append(auto)
            if cpu in ('STM32H743VI','STM32H723ZG'):
                report['images'].append(run_case(target, profile, 'soft', expected, baseline))
            if cpu == 'STM32H743VI':
                archived = archive['targets'][cpu]['builds'][profile+'-TypeProbe']
                report['historicalControl'][profile] = historical_control(
                    target, profile, expected, archived, auto['previousDate'])
            print(cpu, profile, auto['comparison'], flush=True)
    assert sha(COMPILER) == report['compilerSha256']
    report['matchesBaseline'] = all(r.get('comparison') != 'other-differences' for r in report['images'])
    (BASE/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode('ascii'))
    assert report['matchesBaseline'], 'TypeProbe changed beyond the compiler date'
    assert all(c['matchesArchive'] for c in report['historicalControl'].values()), 'Review H743 archive'


if __name__ == '__main__':
    main()
