"""Exercise imported GPIO aliases before and after a structured WITH."""

import argparse
import json
from unittest.mock import patch

import apc
import arm_emulator as arm
import run_f767_imported_gpio_alias as base
from compat.corpus import sha, verify_snapshot
from compat.frontend import CompatibilityError


WORK = base.native.ROOT / 'build/f767-gpio-with-scope'
PROJECT = base.native.ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-Shuttle'
INCLUDES = base.native.ROOT / 'legacy-snapshots/include-dependencies/2a0aa9370b00a96b'
EXPECTED = [*base.EXPECTED, 73]


def fixtures():
    with patch.object(base, 'WORK', WORK / 'base'):
        entry, owner = base.fixtures()
    source = entry.read_text(encoding='ascii')
    count = len(base.EXPECTED)
    source = source.replace('program ImportedPinProbe;', 'program PinWithScopeProbe;')
    source = source.replace('uses ImportedPinOwner;\n',
                            'uses ImportedPinOwner;\ntype TFlagView=record FlagValue:Word; end;\n'
                            '    TTagView=record Text:string[4]; end;\n')
    source = source.replace(f'    Results:array[0..{count}] of DWord;',
                            f'    Results:array[0..{count + 1}] of DWord;\n'
                            '    FlagView:TFlagView; TagView:TTagView;')
    transition = '  Results[4]:=$19990002;'
    assert source.count(transition) == 1
    source = source.replace(transition, '  with FlagView do begin FlagValue:=73; end;\n' + transition)
    source = source.replace(f'  Results[{count}]:=',
                            f'  Results[{count}]:=FlagView.FlagValue;\n  Results[{count + 1}]:=')
    entry = entry.with_name('PinWithScopeProbe.mpas')
    data = source.replace('\n', '\r\n').encode('ascii')
    if entry.exists():
        assert entry.read_bytes() == data, entry
    else:
        entry.write_bytes(data)
    return entry, owner


def import_project():
    snapshots = [verify_snapshot(path) for path in (PROJECT, INCLUDES)]
    try:
        built = apc.build(PROJECT / 'G3D.mppar', [], WORK / 'goz-shuttle', 'release',
                          include_dirs=[INCLUDES], fixes=['ether-address-copies'])
    except CompatibilityError as error:
        result = {'status': 'stopped', 'diagnostic': str(error).replace(str(PROJECT), '$SNAPSHOT')}
        assert 'uDriveFunMit.mpas(137,14)' not in result['diagnostic'] or error.code!='MP022', result
    else:
        result = {'status': built['status']}
    assert snapshots == [verify_snapshot(path) for path in (PROJECT, INCLUDES)]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    entry, owner = fixtures()
    with patch.object(base, 'WORK', WORK), patch.object(base, 'EXPECTED', EXPECTED):
        mparm = base.run_native(entry, owner)
    report = {'target': base.TARGET.name, 'sourceSha256': sha(entry), 'mPARM': mparm,
              'profiles': {}, 'hardwareTested': False}
    if not args.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            result = apc.build(entry, [owner], out, profile, target=base.TARGET.name)
            symbols = (out / (entry.stem + '.symbols.txt')).read_text().splitlines()
            results, = (int(parts[0], 16) for line in symbols
                        if len(parts := line.split()) == 3 and parts[2].endswith('_$$_RESULTS'))
            with base.watch(arm, results) as trace:
                values, _ = arm.execute_target(out, entry.stem, len(EXPECTED), base.MARKER, base.TARGET)
            assert values == EXPECTED, (profile, values)
            code = (out / 'generated' / f'{entry.stem}.pas').read_text(encoding='utf-8')
            assert 'with FlagView do begin FlagValue:=73; end;' in code
            report['profiles'][profile] = {'values': values, 'trace': trace, 'binSha256': result['sha256']}
        report['GOZ-Shuttle'] = import_project()
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
