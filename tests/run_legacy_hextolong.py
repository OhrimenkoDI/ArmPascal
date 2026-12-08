"""Check eight-digit hex values independently and compare mPARM edge cases."""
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
WORK = ROOT / 'build/legacy-hextolong'
SOURCE = ROOT / 'tests/fixtures/HexToLongProbe.mpas'
MARKER = 0x600D0076
BOUNDARY = ROOT / 'tests/fixtures/HexToLongBoundaryProbe.mpas'
BOUNDARY_MARKER = 0x600D0077
NORMAL = '00000000 00000001 7FFFFFFF 80000000 FFFFFFFF 01234567 ABcdEF09 deadBEEF'.split()
EDGE = [0x12345678, 0, *([0] * 11), 0xABCDEFEF, 0x00345678, 0xAB005678, 0xAB005678,
        0x12005678, 0x12000078, 0x5A, 0, 0xABCDEF89, 0xD00DBEEF, 0]
EXPECTED = [*[int(text,16) for text in NORMAL], *EDGE]
BOUNDARY_EXPECTED = [0xAB000000, 0, 0x1AAAAAA5, 0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--reuse-native', action='store_true')
    modes.add_argument('--native-length-limits', action='store_true')
    args = parser.parse_args()
    if args.native_length_limits:
        verify_native_length_limits()
        return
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
            values, stats = native_values(out, built, target, compiler, SOURCE.stem, len(EXPECTED), MARKER,
                                          include_stats=True)
            row = {'values': values, 'instructions': stats['executedInstructions'], 'binSha256': built['sha256'],
                   'inputs': built['inputHashes']}
        assert row['values'] == EXPECTED, (name, row['values'], EXPECTED)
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
    out = WORK/'boundary-release'
    result = apc.build(BOUNDARY, [], out, 'release', target=target.name)
    values, stats = execute_target(out, BOUNDARY.stem, len(BOUNDARY_EXPECTED), BOUNDARY_MARKER, target)
    assert values == BOUNDARY_EXPECTED, values
    report['boundaries'] = {'values': values, 'sourceSha256': sha(BOUNDARY), 'binSha256': result['sha256'],
                            'instructions': stats['executedInstructions']}
    report['status'] = 'passed'
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(target.name, 'release', 'short storage, empty and wide buffers passed', flush=True)


def verify_native_length_limits():
    target = TARGETS['STM32F767ZI']
    root = WORK/'reference-limits'
    native.WORK = root
    compiler = native.prepare_native(target)
    results = {}
    limit = 2_000_000
    marker = 0x600D0078
    for count in (0, 256, 257):
        native.WORK = root/str(count)
        native.WORK.mkdir(exist_ok=True)
        source = native.WORK/'HexToLongLimitProbe.mpas'
        fill = f'for i:=0 to {count-1} do Text[i]:=65; ' if count else ''
        text = ('program HexToLongLimitProbe; var Results:array[0..1]of dword; Text:string[260]; i:Word; begin '
                + fill + f'Text[{count}]:=0; Results[0]:=HexToLong(Text); '
                'Results[1]:=0x600D0078; while true do; end.\r\n')
        source.write_bytes(text.encode('ascii'))
        out, built = native.build_native(compiler, target, source, [], libraries=['__Lib_String.emcl'])
        try:
            values, stats = native_values(out, built, target, compiler, source.stem, 1, marker,
                                          include_stats=True, instruction_limit=limit)
        except AssertionError as exc:
            assert count != 256 and exc.args[0] == (target.name, source.stem, 'native probe did not finish'), exc
            row = {'instructions': limit, 'completed': False}
        else:
            assert count == 256 and values == [0xAAAAAAAA], (count, values)
            row = {'instructions': stats['executedInstructions'], 'values': values, 'completed': True}
        row.update(probeSha256=sha(source), binSha256=built['sha256'])
        results[str(count)] = row
        print(count, row, flush=True)
    (root/'native-length-limits.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
