"""Run the compact F401 square root from SRAM and verify the resident Flash."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from unittest.mock import patch

from arm_emulator import execute_target
import f401_flash_runner as bench
import f401_ram_runner as ram
import run_dma_config as config
import run_f401_sqrt_compact as compact
import run_integer_sqrt_f401 as sqrt


ROOT = ram.ROOT
WORK = ROOT / 'build/f401-sqrt-compact-hardware'
MARKER = config.MARKER
FLASH_BASE = 0x08000000
FLASH_BYTES = 0x40000


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def build_probes():
    samples = compact.samples()
    expected = [sqrt.reference(bits) for bits in samples]
    with patch.object(sqrt, 'INPUTS', samples):
        source = config.write(WORK / 'inputs' / f'{sqrt.NAME}.mpas', sqrt.make_program())
    images = []
    for profile in ('release', 'debug'):
        output = WORK / profile
        image, symbols, result = ram.build(source, [], output, profile, libraries=[sqrt.LIBRARY])
        values, _ = execute_target(output, sqrt.NAME, len(expected), MARKER, ram.RAM_TARGET)
        assert values == expected, profile
        assert ram.sha(image) == result['sha256']
        address, = (value for label, value in symbols.items() if label.endswith('_$$_RESULTS'))
        images.append((image, symbols, {'profile': profile, 'imageSha256': result['sha256'],
                                      'imageBytes': image.stat().st_size, 'resultAddress': address,
                                      'checkedValues': len(expected)}))
    print('Both SRAM images verified in the ARM model.', flush=True)
    return images, expected


def run_probes(images, expected, folder):
    identity = bench.identity(bench.call(folder, 'identity', '-r32', '0xE0042000', 4,
                                         '-r16', '0x1FFF7A22', 2))
    try:
        original, original_reads = bench.read_stable(folder, 'flash-before', FLASH_BASE, FLASH_BYTES)
        for image, symbols, result in images:
            values, metadata = ram.run(image, symbols, result['resultAddress'], len(expected) + 1,
                                       folder / result['profile'], run_ms=750)
            assert values[-1] == MARKER, result['profile']
            assert values[:-1] == expected, next((i for i, pair in enumerate(zip(values, expected))
                                                 if pair[0] != pair[1]), None)
            assert metadata['imageSha256'] == result['imageSha256']
            result['hardware'] = metadata
        _, after_reads = bench.read_stable(folder, 'flash-after', FLASH_BASE, FLASH_BYTES, original)
    finally:
        bench.call(folder, 'resume-flash', '-rst', '-run')
    return {'identity': identity, 'logs': folder.relative_to(ROOT).as_posix(), 'flashSha256': sha(original),
            'before': original_reads, 'after': after_reads}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true', help='Run the verified SRAM images on the authorized F401')
    args = parser.parse_args()
    images, expected = build_probes()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    report = {'status': 'passed', 'hardwareTested': args.execute, 'images': [result for _, _, result in images]}
    if args.execute:
        report['hardware'] = run_probes(images, expected, WORK / 'hardware' / stamp)
    (ROOT / 'reports/f401-sqrt-compact-hardware.json').write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'{len(expected)} square root values matched in both profiles.', flush=True)


if __name__ == '__main__':
    main()
