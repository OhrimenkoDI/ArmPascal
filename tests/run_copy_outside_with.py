"""Exercise the legacy Copy declaration on both sides of a structured WITH."""

import argparse
import json
from unittest.mock import patch

import apc
from arm_emulator import execute_target
import run_legacy_copy as legacy
from compat.corpus import sha, verify_snapshot
from compat.frontend import CompatibilityError


WORK = legacy.native.ROOT / 'build/copy-outside-with'
PROJECT = legacy.native.ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-Shuttle'
INCLUDES = legacy.native.ROOT / 'legacy-snapshots/include-dependencies/2a0aa9370b00a96b'
OWNER = PROJECT / 'Libs/uLibProc.mpas'
EXPECTED = [*legacy.EXPECTED, 73]


def fixture():
    with patch.object(legacy, 'WORK', WORK / 'base'), patch.object(legacy, 'SNAPSHOT', OWNER):
        base, owner = legacy.fixtures()
    source = base.read_text(encoding='ascii')
    count = len(legacy.EXPECTED)
    source = source.replace('program CopyProbe;', 'program CopyOutsideView;')
    source = source.replace('uses LegacyCopySource;\n',
                            'uses LegacyCopySource;\ntype TFlagView=record FlagValue:Word; end;\n'
                            '  TTagView=record Text:string[4]; end;\n')
    source = source.replace(f'var Results:array[0..{count}] of dword;',
                            f'var Results:array[0..{count + 1}] of dword;\n'
                            '  FlagView:TFlagView; TagView:TTagView;')
    call = '  Copy(SourceText,ReceiverText,StartAt-8,8);'
    assert source.count(call) == 1
    source = source.replace(call, call + '\n  with FlagView do begin FlagValue:=73; end;')
    source = source.replace(f'  Results[{count}]:=',
                            f'  Results[{count}]:=FlagView.FlagValue;\n  Results[{count + 1}]:=')
    entry = base.with_name('CopyOutsideView.mpas')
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
        assert 'uTranslate.mpas(81,8)' not in result['diagnostic'] or error.code != 'MP016', result
    else:
        result = {'status': built['status']}
    assert [verify_snapshot(path) for path in (PROJECT, INCLUDES)] == snapshots
    result['inputCounts'] = [len(item['files']) for item in snapshots]
    result['projectSha256'] = sha(PROJECT / 'G3D.mppar')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    verified = [verify_snapshot(path) for path in (PROJECT, INCLUDES)]
    entry, owner = fixture()
    with patch.object(legacy, 'WORK', WORK), patch.object(legacy, 'EXPECTED', EXPECTED):
        native_result = legacy.run_native(entry, owner)
    report = {'sourceSha256': sha(entry), 'ownerInputSha256': sha(OWNER),
              'copyUnitSha256': sha(owner), 'target': legacy.TARGET.name, 'mPARM': native_result,
              'profiles': {}, 'hardwareTested': False}
    if not args.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            result = apc.build(entry, [owner], out, profile, target=legacy.TARGET.name)
            values, _ = execute_target(out, entry.stem, len(EXPECTED), legacy.MARKER, legacy.TARGET)
            assert values == EXPECTED, (profile, values)
            code = (out / 'generated' / f'{entry.stem}.pas').read_text(encoding='utf-8')
            assert code.count('Copy(') == 4 and 'with FlagView do begin FlagValue:=73; end;' in code
            report['profiles'][profile] = {'values': values, 'binSha256': result['sha256']}
        report['GOZ-Shuttle'] = import_project()
    assert verified == [verify_snapshot(path) for path in (PROJECT, INCLUDES)]
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
