"""Verify trailing-space semantics against mPARM on the two legacy targets."""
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
WORK = ROOT / 'build/legacy-rtrim'
SOURCE = ROOT / 'tests/fixtures/RtrimProbe.mpas'
MARKER = 0x600D0071
EXPECTED = list(b' A B\0 \0\0Z\0  \0\0 \0\0Z\0  \0\0 \0\0ZA\t\r\n\0 \0\0Z1234567\xa0\0')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--native-only', action='store_true')
    modes.add_argument('--reuse-native', action='store_true')
    args = parser.parse_args()
    native.WORK = WORK / 'native'
    WORK.mkdir(parents=True, exist_ok=True)
    native_report = WORK / 'native.json'
    report = {'sourceSha256': sha(SOURCE), 'emulator': engine_info(), 'targets': {}}
    if args.reuse_native:
        report = json.loads(native_report.read_text(encoding='utf-8'))
        assert report['sourceSha256'] == sha(SOURCE)
    else:
        for name in ('STM32F767ZI', 'STM32H743VI'):
            target = TARGETS[name]
            compiler = native.prepare_native(target)
            out, built = native.build_native(compiler, target, SOURCE, [], libraries=['__Lib_String.emcl'])
            values = native_values(out, built, target, compiler, SOURCE.stem, len(EXPECTED), MARKER)
            assert values == EXPECTED, (name, values, EXPECTED)
            report['targets'][name] = {'nativeValues': values, 'nativeBinSha256': built['sha256'],
                                       'nativeInputs': built['inputHashes']}
            print(name, len(values), 'native byte checks passed', flush=True)
        native_report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    if args.native_only:
        return
    for name, row in report['targets'].items():
        assert sha(native.WORK / name / 'mikroPascal' / (SOURCE.stem + '.bin')) == row['nativeBinSha256']
        row['profiles'] = {}
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            result = apc.build(SOURCE, [], out, profile, target=name)
            values, _ = execute_target(out, SOURCE.stem, len(EXPECTED), MARKER, TARGETS[name])
            bounded, _ = execute_target(out, SOURCE.stem, len(EXPECTED)+1, MARKER, TARGETS[name], halt=True)
            assert values == row['nativeValues'], (name, profile, values, row['nativeValues'])
            assert bounded == [*values, MARKER], (name, profile, bounded)
            row['profiles'][profile] = {'values': values, 'binSha256': result['sha256'],
                                        'unterminatedInput': 'halt after the valid calls'}
            print(name, profile, len(values), 'byte checks and unterminated input passed', flush=True)
    report['status'] = 'passed'
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
