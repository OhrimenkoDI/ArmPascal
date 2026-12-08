"""Compare mPARM and ARM Pascal handling of archived text after a module."""

import json
from unittest.mock import patch

import apc
from compat.frontend import CompatibilityError
from compat.targets import get_target
import compare_targets as native
from arm_emulator import execute_target
from run_dma_config import write
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT / 'build/f767-module-end'
TARGET = get_target('STM32F767ZI')
PROGRAM = """program BoundaryProbe;
uses TailUnit;
var Results: array[0..1] of DWord;
begin Results[0]:=Value(); Results[1]:=$600D0099; while true do; end.
"""
UNIT = """unit TailUnit;
function Value: DWord;
implementation
function Value: DWord; begin Result:=6599; end;
end.
"""
VALUES = [6599]
MARKER = 0x600D0099


def cases():
    archived_unit = 'unit Archived; implementation end.\n'
    yield 'baseline', UNIT, PROGRAM, None
    yield 'archived-unit', UNIT + archived_unit, PROGRAM, None
    yield 'archived-program', UNIT, PROGRAM + 'program Archived; begin end.\n', None
    yield 'comment-between-end-and-dot', UNIT.replace('end.\n', 'end (* marker *) .\n') + archived_unit, PROGRAM, None
    controlled = UNIT.replace('end.\n', '{$ifdef UNDEFINED}\nend.\n{$endif}\n{$ifndef UNDEFINED}\nend.\n{$endif}\n')
    yield 'inactive-then-active-end', controlled + archived_unit, PROGRAM, None
    yield 'invalid-unit-literal', UNIT + "'unterminated\n", PROGRAM, ('LEX002', 'String not terminated')
    yield 'invalid-program-literal', UNIT, PROGRAM + "'unterminated\n", ('LEX002', 'String not terminated')
    yield 'invalid-unit-conditional', UNIT + '{$ifdef UNDEFINED}\n', PROGRAM, ('PP001', 'ENDIF expected')
    yield 'invalid-program-conditional', UNIT, PROGRAM + '{$ifdef UNDEFINED}\n', ('PP001', 'ENDIF expected')


def run_case(compiler, case, unit, program, rejection, baseline):
    folder = WORK / 'inputs' / case
    source = write(folder / 'BoundaryProbe.mpas', program)
    dependency = write(folder / 'TailUnit.mpas', unit)
    row = {'case': case, 'inputSha256': {path.name: sha(path) for path in (source, dependency)}, 'profiles': {}}

    if rejection:
        code, message = rejection
        try:
            native.build_native(compiler, TARGET, source, [dependency])
        except RuntimeError as err:
            assert message in str(err), err
        else:
            raise AssertionError(f'mPARM accepted malformed input in {case}')
        try:
            apc.build(source, [dependency], WORK / 'invalid' / case, 'release', target=TARGET.name)
        except CompatibilityError as err:
            assert err.code == code, err
            row['diagnostics'] = {'native': message, 'armPascal': code}
            return row
        raise AssertionError(f'ARM Pascal accepted malformed input in {case}')

    native_out, native_result = native.build_native(compiler, TARGET, source, [dependency])
    row['nativeSha256'] = native_result['sha256']
    row['nativeListingSha256'] = sha(native_out / 'BoundaryProbe.lst')
    if baseline:
        assert row['nativeSha256'] == baseline['nativeSha256']
    for profile in ('release', 'debug'):
        out = WORK / 'arm' / case / profile
        result = apc.build(source, [dependency], out, profile, target=TARGET.name, legacy_cli_scope=True)
        values, _ = execute_target(out, 'BoundaryProbe', len(VALUES), MARKER, TARGET)
        assert values == VALUES
        binary = sha(out / 'BoundaryProbe.bin')
        assert binary == result['sha256']
        if baseline:
            assert binary == baseline['profiles'][profile]['sha256']
        metadata = {}
        for module in ('BoundaryProbe', 'TailUnit'):
            code = (out / 'generated' / f'{module}.pas').read_text(encoding='ascii')
            assert 'Archived' not in code
            mapping = json.loads((out / 'generated' / f'{module}.map.json').read_bytes())
            ending = mapping['preprocessor'].get('ignoredAfterModuleEnd')
            if ending:
                metadata[module] = ending['line']
        row['profiles'][profile] = {'sha256': binary, 'values': values, 'archivedAfterLines': metadata}
    return row


def main():
    report = {'status': 'passed', 'hardwareTested': False, 'target': TARGET.name, 'cases': []}
    with patch.object(native, 'WORK', WORK / 'native'):
        compiler = native.prepare_native(TARGET)
        report['nativeCompilerSha256'] = sha(compiler / 'mPARM.exe')
        for case in cases():
            previous = report['cases'][0] if report['cases'] else None
            report['cases'].append(run_case(compiler, *case, previous))
    (ROOT / 'reports/module-end-compatibility.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print('Five valid module variants and four preprocessor rejections passed.', flush=True)


if __name__ == '__main__':
    main()
