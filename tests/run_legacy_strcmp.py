"""Verify lexicographic byte comparison and the signed 16-bit mPARM ABI."""
import argparse
import json
from pathlib import Path

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.corpus import sha
from compat.targets import TARGETS
from emulator_version import engine_info
from run_record_strings import native_values

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'build/legacy-strcmp'
SOURCE = ROOT / 'tests/fixtures/StrCmpProbe.mpas'
MARKER = 0x600D007D
BOUNDARY_MARKER = 0x600D007E
CASES = [('', ''), ('', 'a'), ('a', ''), ('AB', 'AB'), ('A', 'Z'), ('Z', 'A'), ('ab', 'abc'),
         ('abc', 'ab'), ('abcX', 'abcY'), ('ABC', 'abc'), ('same-tail', 'same-tall')]
EDGE = [0, 122, 254, -254, -255, 2, 88, 90, 0]


def expected_values():
    results = []
    for first, last in CASES:
        left = first.encode('ascii') + b'\0'
        right = last.encode('ascii') + b'\0'
        value = next((a-b for a,b in zip(left,right) if a != b), 0)
        assert (value > 0) - (value < 0) == (first > last) - (first < last)
        results.append(value)
    return [value & 0xFFFFFFFF for value in [*results,*EDGE]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse-native', action='store_true')
    args = parser.parse_args()
    expected = expected_values()
    native.WORK = WORK/'native'
    saved = None
    if args.reuse_native:
        saved = json.loads((WORK/'native.json').read_text(encoding='utf-8'))
        assert saved['sourceSha256'] == sha(SOURCE)
    report = {'sourceSha256': sha(SOURCE), 'emulator': engine_info(), 'targets': {}}
    for name in ('STM32F767ZI','STM32H743VI'):
        target = TARGETS[name]
        if saved:
            row = saved['targets'][name]
            image = native.WORK / name / 'mikroPascal' / (SOURCE.stem + '.bin')
            assert sha(image) == row['binSha256']
        else:
            compiler = native.prepare_native(target)
            out, built = native.build_native(compiler, target, SOURCE, [], libraries=['__Lib_String.emcl'])
            values, stats = native_values(out, built, target, compiler, SOURCE.stem, len(expected), MARKER,
                                          include_stats=True)
            row = {'values': values, 'instructions': stats['executedInstructions'], 'binSha256': built['sha256'],
                   'inputs': built['inputHashes']}
        assert row['values'] == expected, (name, row['values'], expected)
        row['profiles'] = {}
        report['targets'][name] = row
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            result = apc.build(SOURCE, [], out, profile, target=name)
            values, stats = execute_target(out, SOURCE.stem, len(expected), MARKER, target)
            assert values == expected, (name, profile, values, expected)
            row['profiles'][profile] = {'values': values, 'binSha256': result['sha256'],
                                        'instructions': stats['executedInstructions']}
            print(name, profile, len(values), 'byte comparison and ABI checks passed', flush=True)
    report['unterminated'] = {}
    target = TARGETS['STM32F767ZI']
    for invalid in ('FirstText', 'SecondText'):
        out = WORK/'bounds'/invalid
        source = WORK/'bounds-source'/invalid/'StrCmpBoundProbe.mpas'
        source.parent.mkdir(parents=True, exist_ok=True)
        program = ('program StrCmpBoundProbe; var Results:array[0..1] of dword; FirstText,SecondText:string[4]; '
                   "i:Byte; begin FirstText:='AB'; SecondText:='B'; "
                   f'for i:=0 to 4 do {invalid}[i]:=65; '
                   'Results[0]:=123; Results[0]:=DWord(LongInt(StrCmp(FirstText,SecondText))); '
                   'Results[1]:=0x600D007E; while True do; end.\r\n')
        source.write_bytes(program.encode('ascii'))
        result = apc.build(source, [], out, 'release', target=target.name)
        values, _ = execute_target(out, source.stem, 1, BOUNDARY_MARKER, target, halt=True)
        assert values == [123], (invalid, values)
        report['unterminated'][invalid] = {'binSha256': result['sha256'], 'sourceSha256': sha(source),
                                          'resultUnchanged': values == [123], 'halted': True}
    report['status'] = 'passed'
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
