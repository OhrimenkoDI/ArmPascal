"""Check normal signed values independently and compare edge cases with mPARM."""
import argparse
import json
from pathlib import Path

import apc
from compat.corpus import sha
from compat.targets import TARGETS
import compare_targets as native
from arm_emulator import execute_target
from emulator_version import engine_info
from run_record_strings import native_values

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'build/legacy-strtoint'
SOURCE = ROOT / 'tests/fixtures/StrToIntProbe.mpas'
MARKER = 0x600D0074
BOUNDARY = ROOT / 'tests/fixtures/StrToIntBoundaryProbe.mpas'
BOUNDARY_MARKER = 0x600D0075
NORMAL = '0 7 42 12345 32766 32767 -1 -9 -4000 -32767 -32768 -00009 00007'.split()
EDGE = [0, -32768, 32767, -1, 0, 1, 0, 42, 4200, 402, 19234, 107, -42, -420,
        -458, 458, 0, 0, 0, 0, 0, -12345, -12340, 0, -42, -29, 217, -32768, -3025, -1234,
        45, 52, 0, 254]
EXPECTED = [value & 0xFFFFFFFF for value in [*map(int, NORMAL), *EDGE]]
BOUNDARY_EXPECTED = [72, (-7) & 0xFFFFFFFF, 7, 0]


def reference(source, target, expected, marker, directory, saved, *, limit):
    native.WORK = directory
    image = directory / target.name / 'mikroPascal' / (source.stem + '.bin')
    if saved is not None:
        assert sha(image) == saved['binSha256'] and saved['values'] == expected
        return saved
    compiler = native.prepare_native(target)
    out, built = native.build_native(compiler, target, source, [], libraries=['__Lib_String.emcl'])
    values, stats = native_values(out, built, target, compiler, source.stem, len(expected), marker,
                                  include_stats=True, instruction_limit=limit)
    assert values == expected, (target.name, values, expected)
    return {'values': values, 'instructions': stats['executedInstructions'], 'binSha256': built['sha256'],
            'inputs': built['inputHashes']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse-native', action='store_true')
    args = parser.parse_args()
    saved = None
    if args.reuse_native:
        saved = json.loads((WORK/'native.json').read_text(encoding='utf-8'))
        assert saved['sourceSha256'] == sha(SOURCE)
    report = {'sourceSha256': sha(SOURCE), 'emulator': engine_info(), 'targets': {}}
    for name in ('STM32F767ZI','STM32H743VI'):
        target = TARGETS[name]
        row = reference(SOURCE, target, EXPECTED, MARKER, WORK/'native',
                        saved['targets'][name] if saved else None, limit=5_000_000)
        row['profiles'] = {}
        report['targets'][name] = row
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            result = apc.build(SOURCE, [], out, profile, target=name)
            values, stats = execute_target(out, SOURCE.stem, len(EXPECTED), MARKER, target)
            bounded, _ = execute_target(out, SOURCE.stem, len(EXPECTED)+1, MARKER, target, halt=True)
            assert values == row['values'] and bounded == [*values, MARKER], (name, profile, values, bounded)
            row['profiles'][profile] = {'values': values, 'binSha256': result['sha256'],
                                        'instructions': stats['executedInstructions'],
                                        'unterminatedInput': 'halt after the valid calls'}
            print(name, profile, len(values), 'checks and bounded input passed', flush=True)
    target = TARGETS['STM32F767ZI']
    maximum = WORK/'native-boundary'
    saved_maximum = None
    if args.reuse_native:
        saved_maximum = json.loads((maximum/'native.json').read_text(encoding='utf-8'))
        assert saved_maximum['sourceSha256'] == sha(BOUNDARY)
    row = reference(BOUNDARY, target, BOUNDARY_EXPECTED, BOUNDARY_MARKER, maximum, saved_maximum,
                    limit=10_000_000)
    out = WORK/'boundary-release'
    result = apc.build(BOUNDARY, [], out, 'release', target=target.name)
    values, stats = execute_target(out, BOUNDARY.stem, len(BOUNDARY_EXPECTED), BOUNDARY_MARKER, target,
                                   instruction_limit=5_000_000)
    assert values == row['values'], values
    row['sourceSha256'] = sha(BOUNDARY)
    row['release'] = {'values': values, 'binSha256': result['sha256'],
                      'instructions': stats['executedInstructions']}
    report['maximumCapacity'] = row
    report['status'] = 'passed'
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(target.name, 'release', 'maximum capacity checked', values, flush=True)


if __name__ == '__main__':
    main()
