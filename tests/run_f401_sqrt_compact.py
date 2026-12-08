"""Check the compact binary32 square root and its GozStend build impact."""

import json
import random
import struct
from unittest.mock import patch

import apc
from arm_emulator import execute_target
from compat.targets import TARGETS
import run_dma_config as config
import run_goz_f401_pwm_cases as pwm
import run_goz_f401_tim3 as tim3
import run_goz_f401_tim3_writes as previous
import run_integer_sqrt_f401 as sqrt
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT / 'build/parallel-f401-size'
REPORT = ROOT / 'reports/f401-sqrt-compact.json'


def samples():
    mantissas = (0, 1, 0x2AAAAA, 0x3FFFFF, 0x400000, 0x555555, 0x7FFFFE, 0x7FFFFF)
    words = set(sqrt.INPUTS)
    words.update(sign << 31 | exponent << 23 | fraction
                 for sign in (0, 1) for exponent in range(256) for fraction in mantissas)
    for power in range(1, 32):
        for delta in (-1, 0, 1):
            root = (1 << power) + delta
            square, = struct.unpack('<I', struct.pack('<f', root * root))
            words.update((square - 1, square, square + 1))
    generator = random.Random(401)
    words.update(generator.randrange(0x3F800000, 0x5E800000) for _ in range(256))
    return sorted(words)


def routine_stats(folder):
    stats = json.loads((folder / 'build-statistics.json').read_bytes())
    routines = stats['functions']
    root, = (routine for routine in routines if routine['name'].startswith('MIKROINTEGERSQRTF401_$$_MIKROSQRTINT16'))
    names = {routine['address']: routine['name'] for routine in routines}
    return {'instructionBytes': root['instructionBytes'],
            'directCalls': [names[site['target']] for site in root['calls'] if site.get('target') in names]}


def scalar_probes(inputs):
    with patch.object(sqrt, 'INPUTS', inputs):
        source = config.write(WORK / 'inputs' / f'{sqrt.NAME}.mpas', sqrt.make_program())
    expected = [sqrt.reference(bits) for bits in inputs]
    probes = []
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        for profile in ('debug', 'release'):
            out = WORK / 'sqrt' / name / profile
            build = apc.build(source, [], out, profile, target=name, libraries=[sqrt.LIBRARY])
            actual, execution = execute_target(out, sqrt.NAME, len(inputs), config.MARKER, TARGETS[name])
            assert actual == expected, next(((hex(bits), got, want) for bits, got, want in
                                             zip(inputs, actual, expected) if got != want), None)
            assert sha(out / f'{sqrt.NAME}.bin') == build['sha256']
            probes.append({'target': name, 'profile': profile, 'imageSha256': build['sha256'],
                           'instructions': execution['executedInstructions'], **routine_stats(out)})
    return {'casesPerImage': len(inputs), 'sourceSha256': sha(source), 'images': probes}


def compare_goz():
    native = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    source_root = ROOT / native['runPath'] / 'inputs'
    for name, digest in native['sourceHashes'].items():
        assert sha(source_root / name) == digest, name
    baseline = json.loads((ROOT / 'reports/goz-f401-tim3-writes.json').read_bytes())
    before = {row['profile']: row for row in baseline['profiles']}
    with patch.object(tim3, 'WORK', WORK / 'gozstend'):
        profiles = tim3.compare_images(tim3.BASELINE, source_root / 'F401.mppar', extra_fixes=[pwm.FIX])
    for result in profiles:
        profile = result['profile']
        original = before[profile]
        old_out = previous.WORK / 'gozstend' / profile
        new_out = WORK / 'gozstend' / profile
        assert sha(old_out / 'MyProject.bin') == original['imageSha256']
        assert result['traceSha256'] == original['traceSha256']
        assert result['staticRamBytes'] == original['staticRamBytes']
        assert result['flashBytes'] < original['flashBytes']
        old, new = routine_stats(old_out), routine_stats(new_out)
        assert old['directCalls'].count('fpc_shr_qword') == 5
        assert 'fpc_shl_qword' in old['directCalls']
        assert not any(name.startswith('fpc_') for name in new['directCalls'])
        assert new['instructionBytes'] < old['instructionBytes']
        result.pop('beforeFlashBytes')
        result['oldImageSha256'] = original['imageSha256']
        result['oldFlashBytes'] = original['flashBytes']
        result['oldSquareRoot'] = old
        result['squareRoot'] = new
    return profiles


def main():
    report = {'status': 'passed', 'hardwareAccessed': False,
              'squareRoot': scalar_probes(samples()), 'gozstend': compare_goz()}
    REPORT.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    for row in report['gozstend']:
        print(row['profile'], row['oldFlashBytes'], '->', row['flashBytes'], 'bytes')
    print(report['squareRoot']['casesPerImage'], 'binary32 values passed on each of six ARM images.')


if __name__ == '__main__':
    main()
