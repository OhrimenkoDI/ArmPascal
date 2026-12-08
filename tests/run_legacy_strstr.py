"""Verify byte-string search with Python and the mPARM ABI."""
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
WORK = ROOT / 'build/legacy-strstr'
SOURCE = ROOT / 'tests/fixtures/StrstrProbe.mpas'
MARKER = 0x600D0079
BOUNDARY_MARKER = 0x600D007A
CASES = [('1.25','.'),('125','.'),('.125','.'),('125.','.'),('ababa','aba'),('aababa','aba'),
         ('aaaaab','aaab'),('ABCabc','abc'),('abc','ABC'),('abc','abcd'),('xxab','abc')]
EDGE = [-1, -1, -1, 1, 0, 1, -1, 1, 0, 300, 1, 46, 0, 4, 255, 0, 1, 1]
EXPECTED = [value & 0xFFFFFFFF for value in [*[haystack.find(pattern) for haystack,pattern in CASES], *EDGE]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--native-only', action='store_true')
    modes.add_argument('--reuse-native', action='store_true')
    args = parser.parse_args()
    native.WORK = WORK/'native'
    native_report = WORK/'native.json'
    if args.reuse_native:
        report = json.loads(native_report.read_text(encoding='utf-8'))
        assert report['sourceSha256'] == sha(SOURCE)
    else:
        report = {'sourceSha256': sha(SOURCE), 'targets': {}}
        for name in ('STM32F767ZI','STM32H743VI'):
            target = TARGETS[name]
            compiler = native.prepare_native(target)
            out, built = native.build_native(compiler, target, SOURCE, [], libraries=['__Lib_String.emcl'])
            values, stats = native_values(out, built, target, compiler, SOURCE.stem, len(EXPECTED), MARKER,
                                          include_stats=True)
            assert values == EXPECTED, (name, values, EXPECTED)
            report['targets'][name] = {'values': values, 'instructions': stats['executedInstructions'],
                                       'binSha256': built['sha256'], 'inputs': built['inputHashes']}
        native_report.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    if args.native_only:
        return
    report['emulator'] = engine_info()
    for name,row in report['targets'].items():
        image = native.WORK / name / 'mikroPascal' / (SOURCE.stem + '.bin')
        assert sha(image) == row['binSha256'] and row['values'] == EXPECTED
        row['profiles'] = {}
        for profile in ('debug', 'release'):
            out = WORK/name/profile
            result = apc.build(SOURCE, [], out, profile, target=name)
            values, stats = execute_target(out, SOURCE.stem, len(EXPECTED), MARKER, TARGETS[name])
            assert values == row['values'], (name, profile, values, EXPECTED)
            row['profiles'][profile] = {'values': values, 'binSha256': result['sha256'],
                                        'instructions': stats['executedInstructions']}
            print(name, profile, len(values), 'search and ABI checks passed', flush=True)
    report['unterminated'] = {}
    target = TARGETS['STM32F767ZI']
    for invalid in ('Haystack', 'Needle'):
        out = WORK/'bounds'/invalid
        source = WORK/'bounds-source'/invalid/'StrstrBoundProbe.mpas'
        source.parent.mkdir(parents=True, exist_ok=True)
        program = ('program StrstrBoundProbe; var Results:array[0..1] of dword; Haystack,Needle:string[4]; '
                   "i:Byte; begin Haystack:='AB'; Needle:='B'; "
                   f'for i:=0 to 4 do {invalid}[i]:=65; '
                   'Results[0]:=123; Results[0]:=strstr(Haystack,Needle); '
                   'Results[1]:=0x600D007A; while True do; end.\r\n')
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
