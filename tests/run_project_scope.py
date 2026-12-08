"""Compare saved native scope observations with FPC ARM builds and run F401 build attempts."""
from datetime import datetime, timezone
import json
from pathlib import Path

import apc
from compat.corpus import verify_snapshot
from compat.frontend import CompatibilityError
from compat.project import read_project
from compat.targets import TARGETS
from emulator_version import engine_info
from run_record_layout import observe
from run_systick_legacy import corrected_unit, sha
from verify_native_project_scope import main as verify_native


ROOT = apc.ROOT
WORK = ROOT/'build/project-scope'
NATIVE = ROOT/'reports/native-project-scope-investigation.json'
COMPILER = ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'
TARGET = TARGETS['STM32F401CC']


def native_matrix(report):
    originals = json.loads(NATIVE.read_bytes())['cases']
    for row in originals:
        case = row['case']
        folder = ROOT/'build/native-project-scope'/case
        main = folder/'NativeScopeProbe.mpas'
        units = [folder/p for p in row['unitOrder']]
        implicit = row['mode'] == 'all-cli-project-all'
        expected = row.get('values')
        # Preserve FPC's explicit-import path with the mode disabled. Verified
        # legacy mode rejects this syntax at the unit interface boundary.
        if case == 'worker-explicit-implementation-main-cli-project-all':
            expected = [26, 1]
        guarded_type = case.startswith('collision-type-') and case.endswith('-none')
        if guarded_type:
            expected = None
        for profile in ('debug', 'release'):
            out = WORK/case/profile
            measured = {'case': case, 'profile': profile, 'nativeValues': row.get('values')}
            try:
                result = apc.build(main, units, out, profile, target=TARGET.name, legacy_cli_scope=implicit)
            except (CompatibilityError, RuntimeError) as exc:
                assert expected is None, (case, str(exc))
                if guarded_type or case.startswith(('duplicate-', 'unused-public-duplicate', 'collision-', 'worker-explicit-implementation-all')):
                    assert isinstance(exc, CompatibilityError) and exc.code == 'MP028', (case, str(exc))
                else:
                    assert 'Identifier not found' in str(exc), (case, str(exc))
                assert not (out/'build-result.json').exists()
                measured['diagnostic'] = str(exc)
            else:
                assert expected is not None, case
                values, stats = observe(out, main.stem, 2, 0x600D0099, TARGET)
                assert values == expected, (case, values, expected)
                image = out/(main.stem+'.bin')
                assert sha(image) == result['sha256']
                measured.update(imageSha256=sha(image), values=values, execution=stats,
                                flashBytes=result['flashBytes'], staticRamBytes=result['staticRamBytes'])
            report['nativeComparisons'].append(measured)


def additional_probes(report):
    folder = WORK/'inputs'
    folder.mkdir(parents=True, exist_ok=True)

    def write(name, source):
        path = folder/(name+'.mpas')
        path.write_bytes('\r\n'.join(source.splitlines()).encode('ascii')+b'\r\n')
        report['inputHashes'][path.relative_to(ROOT).as_posix()] = sha(path)
        return path

    one = write('ScopeOne', '''unit ScopeOne;
type Collision = Word; TRec = record X: Word; end;
var SharedText: string[5]; Pair: TRec;
function PartA: Word;
implementation function PartA: Word; begin Result := 20; end;
end.''')
    two = write('ScopeTwo', '''unit ScopeTwo; interface
type Collision = Byte; TKind = (Green, Blue);
function PartB: Word;
implementation function PartB: Word; begin Result := 70; end;
end.''')
    main = write('MixedScope', '''program MixedScope; uses { scope } ScopeTwo;
var Results: array[0..3] of DWord;
begin
  SharedText := 'AB'; Pair.X := 41;
  Results[0] := PartA()+PartB()+SizeOf(Collision);
  Results[1] := Length(SharedText); Results[2] := Pair.X+Ord(Blue);
  Results[3] := $600D0099; while true do;
end.''')
    for profile in ('debug', 'release'):
        out = WORK/'mixed'/profile
        result = apc.build(main, [one, two], out, profile, target=TARGET.name, legacy_cli_scope=True)
        assert result['moduleScope']['implicitMainUnits'] == ['ScopeOne']
        values, stats = observe(out, main.stem, 3, 0x600D0099, TARGET)
        assert values == [91, 2, 42], values
        assert 'ScopeTwo' not in (out/'generated/ScopeOne.pas').read_text()
        assert 'ScopeOne' not in (out/'generated/ScopeTwo.pas').read_text()
        assert sha(out/(main.stem+'.bin')) == result['sha256']
        report['additional'].append({'case': 'mixed', 'profile': profile, 'values': values, 'execution': stats,
                                     'imageSha256': result['sha256'], 'flashBytes': result['flashBytes'],
                                     'staticRamBytes': result['staticRamBytes']})

    enum = write('OtherEnum', 'unit OtherEnum; const Blue=1; implementation end.')
    bad_cases = [
        ('enum-collision', 'program BadScope; begin end.', [two, enum], 'Conflicting public CLI declarations'),
        ('explicit-type-conflict', 'program BadScope; uses ScopeOne, ScopeTwo; begin end.', [one, two], 'Ambiguous public CLI type'),
        ('main-type-conflict', 'program BadScope; uses ScopeTwo; type Collision=DWord; begin end.', [one, two], 'Main declaration conflicts'),
        ('mapped-fpc-error', 'program BadScope; uses ScopeTwo; begin MissingName; end.', [one, two], '(1,40) Error: Identifier not found "MissingName"'),
    ]
    for name, source, units, expected in bad_cases:
        path = write('BadScope'+name, source)
        out = WORK/name
        try:
            apc.build(path, units, out, 'debug', target=TARGET.name, legacy_cli_scope=True)
        except (CompatibilityError, RuntimeError) as exc:
            assert expected in str(exc), (name, str(exc))
            assert not (out/'build-result.json').exists()
            report['additional'].append({'case': name, 'diagnostic': str(exc)})
        else:
            raise AssertionError(name)


def project_attempts(report):
    snapshot = ROOT/'legacy-snapshots/autonomy-20261206/GozStend'
    verify_snapshot(snapshot)
    project = snapshot/'F401.mppar'
    cfg = read_project(project)
    files = [(snapshot/f.replace('\\', '/')).resolve() for f in cfg['files'] if f.lower().endswith('.mpas')]
    definitions = [(snapshot/f.replace('\\', '/')).resolve() for f in cfg['definesFiles']]
    assert all(p.is_relative_to(snapshot) and p.is_file() for p in [*files, *definitions])
    dependencies = json.loads((ROOT/'reports/include-dependencies.json').read_bytes())
    includes = [ROOT/p for p in dependencies['bindings'].get('GozStend/F401.mppar', [])]
    for directory in includes:
        assert directory.resolve().is_relative_to(ROOT/'legacy-snapshots/include-dependencies')
        verify_snapshot(directory)
    original, derived, correction = corrected_unit()
    assert files.count(original) == 1
    report['inputHashes'].update({p.relative_to(ROOT).as_posix(): sha(p) for p in [project, *files, *definitions, derived]})
    report['project'] = {'target': cfg['target'], 'clockHz': cfg['clockHz'], 'selection': cfg['files'],
                         'snapshotManifestSha256': sha(snapshot/'corpus-manifest.json'),
                         'reloadCorrection': correction, 'attempts': []}
    try:
        for name, inputs in [('original', files), ('derived', [derived if p == original else p for p in files])]:
            out = WORK/'GozStend'/name
            try:
                apc.build(inputs[0], inputs[1:], out, 'release', target=cfg['target'], legacy_cli_scope=True,
                          libraries=['gpio-f401', 'nvic-f401', 'systick-f401'], defines_files=definitions, include_dirs=includes)
            except (CompatibilityError, RuntimeError) as exc:
                assert not (out/'build-result.json').exists()
                if name == 'original':
                    assert isinstance(exc, CompatibilityError) and exc.code == 'MP024' and exc.line == 49
                else:
                    assert 'Identifier not found "USART1_SR"' in str(exc), str(exc)
                    generated = out/'generated/MyProject.pas'
                    assert sha(files[0]) == report['inputHashes'][files[0].relative_to(ROOT).as_posix()]
                    report['project']['translatedMainSha256'] = sha(generated)
                report['project']['attempts'].append({'copy': name, 'status': 'rejected', 'diagnostic': str(exc)})
            else:
                raise AssertionError('Expected the known outstanding F401 dependencies to be diagnosed')
    finally:
        verify_snapshot(snapshot)


def main():
    verify_native()
    tracked = [Path(__file__), ROOT/'apc.py', ROOT/'tests/run_record_layout.py', ROOT/'tests/run_systick_legacy.py',
               *(ROOT/'compat').glob('*.py')]
    report = {'status': 'running', 'createdUtc': datetime.now(timezone.utc).isoformat(), 'hardwareAccessed': False,
              'compilerSha256': sha(COMPILER), 'nativeReportSha256': sha(NATIVE), 'emulator': engine_info(),
              'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in tracked},
              'inputHashes': {}, 'nativeComparisons': [], 'additional': []}
    try:
        native_matrix(report)
        additional_probes(report)
        project_attempts(report)
        assert all(sha(ROOT/p) == h for p, h in report['inputHashes'].items())
        report['summary'] = {'armImages': sum('values' in x for x in report['nativeComparisons'] + report['additional']),
                             'rejections': sum('diagnostic' in x for x in report['nativeComparisons'] + report['additional']),
                             'projectBuilds': 0}
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', failure=str(exc))
        raise
    finally:
        (ROOT/'reports/project-scope-validation.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(report['summary'])


if __name__ == '__main__':
    main()
