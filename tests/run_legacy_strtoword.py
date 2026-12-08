"""Compare StrToWord results with mPARM on F767 and H743."""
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
WORK = ROOT / 'build/legacy-strtoword'
SOURCE = ROOT / 'tests/fixtures/StrToWordProbe.mpas'
MARKER = 0x600D0072
BOUNDARY = ROOT / 'tests/fixtures/StrToWordBoundaryProbe.mpas'
BOUNDARY_MARKER = 0x600D0073
BOUNDARY_EXPECTED = [72, 7, 0]
EXPECTED = [0, 0, 9, 42, 65535, 0, 34463, 1, 42, 4200, 402, 12340, 19234, 107, 65507,
            65078, 49, 25364, 0, 0, 0, 0, 65507, 217, 65535, 3025, 65432, 54, 50, 0, 254]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--native-only', action='store_true')
    modes.add_argument('--reuse-native', action='store_true')
    args = parser.parse_args()
    native.WORK = WORK / 'native'
    WORK.mkdir(parents=True, exist_ok=True)
    native_report = WORK / 'native.json'
    report = {'sourceSha256': sha(SOURCE), 'targets': {}}
    if args.reuse_native:
        report = json.loads(native_report.read_text(encoding='utf-8'))
        assert report['sourceSha256'] == sha(SOURCE)
    else:
        for name in ('STM32F767ZI', 'STM32H743VI'):
            target = TARGETS[name]
            compiler = native.prepare_native(target)
            out, built = native.build_native(compiler, target, SOURCE, [], libraries=['__Lib_String.emcl'])
            values, stats = native_values(out, built, target, compiler, SOURCE.stem, len(EXPECTED), MARKER,
                                          include_stats=True)
            assert values == EXPECTED, (name, values, EXPECTED)
            report['targets'][name] = {'values': values, 'instructions': stats['executedInstructions'],
                                       'binSha256': built['sha256'], 'inputs': built['inputHashes']}
            print(name, len(values), 'native checks passed', flush=True)
        native_report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    if args.native_only:
        boundary_oracle(False)
        return
    report['emulator'] = engine_info()
    for name,row in report['targets'].items():
        assert row['values'] == EXPECTED
        assert sha(native.WORK / name / 'mikroPascal' / (SOURCE.stem + '.bin')) == row['binSha256']
        row['profiles'] = {}
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            result = apc.build(SOURCE, [], out, profile, target=name)
            values, stats = execute_target(out, SOURCE.stem, len(EXPECTED), MARKER, TARGETS[name])
            bounded, _ = execute_target(out, SOURCE.stem, len(EXPECTED)+1, MARKER, TARGETS[name], halt=True)
            assert values == row['values'], (name, profile, values, row['values'])
            assert bounded == [*values, MARKER], (name, profile, bounded)
            row['profiles'][profile] = {'values': values, 'binSha256': result['sha256'],
                                        'instructions': stats['executedInstructions'],
                                        'unterminatedInput': 'halt after the valid calls'}
            print(name, profile, len(values), 'checks and unterminated input passed', flush=True)
    report['maximumCapacity'] = boundary_oracle(args.reuse_native)
    target = TARGETS['STM32F767ZI']
    out = WORK / 'boundary-release'
    result = apc.build(BOUNDARY, [], out, 'release', target=target.name)
    values, stats = execute_target(out, BOUNDARY.stem, len(BOUNDARY_EXPECTED), BOUNDARY_MARKER, target,
                                   instruction_limit=5_000_000)
    assert values == report['maximumCapacity']['values'], values
    report['maximumCapacity']['release'] = {'values': values, 'binSha256': result['sha256'],
                                            'instructions': stats['executedInstructions']}
    print(target.name, 'release', 'maximum capacity checked', values, flush=True)
    report['status'] = 'passed'
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


def boundary_oracle(reuse):
    native.WORK = WORK / 'native-boundary'
    target = TARGETS['STM32F767ZI']
    path = native.WORK / 'native.json'
    if reuse:
        row = json.loads(path.read_text(encoding='utf-8'))
    else:
        compiler = native.prepare_native(target)
        out, built = native.build_native(compiler, target, BOUNDARY, [])
        values, stats = native_values(out, built, target, compiler, BOUNDARY.stem, len(BOUNDARY_EXPECTED),
                                      BOUNDARY_MARKER, include_stats=True, instruction_limit=8_000_000)
        row = {'sourceSha256': sha(BOUNDARY), 'values': values, 'binSha256': built['sha256'],
               'instructions': stats['executedInstructions']}
        path.write_text(json.dumps(row, indent=2) + '\n', encoding='utf-8')
    binary = native.WORK / target.name / 'mikroPascal' / (BOUNDARY.stem + '.bin')
    assert sha(BOUNDARY) == row['sourceSha256'] and sha(binary) == row['binSha256']
    assert row['values'] == BOUNDARY_EXPECTED, row
    return row


if __name__ == '__main__':
    main()
