"""Check the GOZ-Window tMainVar declaration against native and ARM binaries."""
import argparse
import json

import apc
import compare_targets as native
from arm_emulator import execute_target
from compat.absolute_ram import WINDOW_START, WINDOW_END
from compat.targets import TARGETS
from emulator_version import engine_info
from run_record_strings import native_values


ROOT = native.ROOT
WORK = ROOT / 'build/f767-mainvar-layout'
INPUT = ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-Window/VarConst/uMainVar.mpas'
INPUT_SHA = 'e2401d25bce6c9384d43a0aff0c8e7969a627d73bce1ac206f0d019a2d6c0b67'
MARKER = 0x600D0099


def expected_offsets():
    fields = {}
    words32 = ('MainStatus InpPhys InpProg InpMask InpUser OutPhys OutProg OutMask OutUser '
               'InpUARTPhys InpUARTProg InpUARTMask InpUARTUser')
    fields.update(zip(words32.split(), range(0, 52, 4), strict=True))
    fields.update(zip('WinState WinStateInd WinControl WinControlInd'.split(),
                      range(52, 60, 2), strict=True))
    words32 = ('Date Time DTime MinDist MinDelay MaxDelay MidDelay Channel_1 Channel_2 '
               'Channel_3 Channel_4 StateHi StateLo')
    fields.update(zip(words32.split(), range(60, 112, 4), strict=True))
    fields['CompileState'] = 112
    for name, offset in zip(('ProgCount', 'ProgState', 'ProgPointer', 'StackPointer', 'arStack'),
                            range(112, 132, 4), strict=True):
        fields['CompileState.' + name] = offset
    fields.update((f'CompileState.arStack[{i}]', 128 + i * 4) for i in range(10))
    fields.update({'ProgramLine': 168, 'ProgramLine.CommandDW': 168,
                   'ProgramLine.ArLongint': 172, 'ProgramLine.ArReal': 204})
    fields.update((f'ProgramLine.ArLongint[{i}]', 172 + i * 4) for i in range(8))
    fields.update((f'ProgramLine.ArReal[{i}]', 204 + i * 4) for i in range(8))
    fields.update({'MSGPtStr': 236, 'MSGPtEnd': 238})
    return fields


def make_probe(source, fields, *, fixed=False, units=()):
    assert native.sizes.sha(INPUT) == INPUT_SHA
    raw = INPUT.read_bytes().decode('cp1251')
    start = raw.index('const\r\n')
    end = raw.index('\r\nvar\r\n', raw.index('  tMainVar = record'))
    declaration_lines = raw[start:end].splitlines()
    declarations = [line.partition('//')[0].rstrip() for line in declaration_lines]
    lengths = {'Probe': 240, 'Probe.CompileState': 56, 'Probe.ProgramLine': 68,
               'Probe.CompileState.arStack': 40, 'Probe.ProgramLine.ArLongint': 32,
               'Probe.ProgramLine.ArReal': 32}
    checks = {f'SizeOf({name})': value for name, value in lengths.items()}
    checks.update((f'DWord(@Probe.{name})-DWord(@Probe)', offset)
                  for name, offset in fields.items())
    variables = ['var Probe: tMainVar;']
    statements = [f'  Results[{i}] := {expr};' for i, expr in enumerate(checks)]
    if fixed:
        variables = ['var Probe: tMainVar; absolute 0x2000F000;',
                     '    MainStatusAlias: DWord; absolute 0x2000F000;']
        extra = {'DWord(@Probe)': 0x2000F000, 'Probe.MainStatus': 0, 'Probe.MSGPtEnd': 0}
        statements.extend(f'  Results[{i}] := {expr};'
                          for i, expr in enumerate(extra, start=len(checks)))
        checks.update(extra)
        statements.extend(('  Probe.MainStatus := 0xC1102051;',
                           f'  Results[{len(checks)}] := MainStatusAlias;'))
        checks['MainStatusAlias after write to Probe.MainStatus'] = 0xC1102051
    if units:
        block, aliases = units
        write_pascal(block, [f'unit {block.stem};', *declarations, variables[0], 'implementation', 'end.', ''])
        write_pascal(aliases, [f'unit {aliases.stem};', 'var ' + variables[1].strip(),
                               'implementation', 'end.', ''])
        declarations = [f'uses {block.stem}, {aliases.stem};']
        variables = []
    results_prefix = '    ' if variables else 'var '
    code = [f'program {source.stem};', *declarations, *variables,
            f'{results_prefix}Results: array [0..{len(checks)}] of DWord;',
            'begin', *statements, f'  Results[{len(checks)}] := {chr(36)}{MARKER:X};',
            '  while true do;', 'end.', '']
    write_pascal(source, code)
    return checks


def write_pascal(source, lines):
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes('\r\n'.join(lines).encode('ascii'))


def check(values, checks, label):
    assert len(values) == len(checks)
    differences = [(field, expected, actual)
                   for (field, expected), actual in zip(checks.items(), values, strict=True)
                   if expected != actual]
    assert not differences, (label, differences)


def run_native(target, compiler, source, checks):
    out, built = native.build_native(compiler, target, source, [])
    values = native_values(out, built, target, compiler, source.stem, len(checks), MARKER)
    check(values, checks, 'mPARM')
    print(f'mPARM {source.stem}: {len(checks)} layout checks passed', flush=True)
    return {'binSha256': built['sha256'], 'inputs': built['inputHashes'],
            'listingSha256': native.sizes.sha(out / (source.stem + '.lst'))}


def reject_wrong_sizes(target):
    source = WORK / 'probe/WrongMainVarSize.mpas'
    diagnostics = {}
    for size in (236, 244):
        write_pascal(source, [f'program {source.stem};',
                              f'type T = record Payload: array[0..{size-1}] of Byte; end;',
                              'var Probe: T; absolute 0x2000F000;',
                              'begin end.', ''])
        out = WORK / f'wrong-size-{size}'
        try:
            apc.build(source, [], out, 'release', target=target.name)
        except RuntimeError as err:
            expected = 'MP006: Fixed DTCM record must fill the 240-byte application window'
            assert expected in str(err), str(err)
            assert not (out / 'build-result.json').exists()
            diagnostics[str(size)] = expected
        else:
            raise AssertionError(f'Unexpected fixed DTCM acceptance for {size} bytes')
    return diagnostics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only', action='store_true')
    args = parser.parse_args()
    target = TARGETS['STM32F767ZI']
    fields = expected_offsets()
    source = WORK / 'probe/MainVarLayoutProbe.mpas'
    checks = make_probe(source, fields)
    native.WORK = WORK / 'native'
    compiler = native.prepare_native(target)
    native_report = run_native(target, compiler, source, checks)
    fixed_source = WORK / 'probe/MainVarFixedOracle.mpas'
    fixed_checks = make_probe(fixed_source, fields, fixed=True)
    fixed_report = run_native(target, compiler, fixed_source, fixed_checks)
    fixed_report.update({'probeSha256': native.sizes.sha(fixed_source),
                         'additionalChecks': {key: value for key, value in fixed_checks.items() if key not in checks}})
    if args.native_only:
        return
    report = {'source': INPUT.relative_to(ROOT).as_posix(), 'sourceSha256': INPUT_SHA,
              'probeSha256': native.sizes.sha(source), 'target': target.name,
              'hardwareTested': False, 'emulator': engine_info(),
              'scope': 'Normal and fixed DTCM layout, startup writes and cross-unit scalar aliasing',
              'mPARM': native_report, 'mPARMFixed': fixed_report, 'checks': checks, 'armPascal': {}}
    arm_source = WORK / 'probe/MainVarFixedProbe.mpas'
    units = [arm_source.with_name(name + '.mpas') for name in ('FixedMainBlock', 'FixedMainAliases')]
    assert make_probe(arm_source, fields, fixed=True, units=units) == fixed_checks
    report['armPascalFixed'] = {}
    report['armPascalFixedInputs'] = {path.name: native.sizes.sha(path) for path in (arm_source, *units)}
    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(source, [], out, profile, target=target.name)
        actual, stats = execute_target(out, source.stem, len(checks), MARKER, target)
        check(actual, checks, profile)
        report['armPascal'][profile] = {'binSha256': result['sha256'],
                                      'disasmSha256': native.sizes.sha(out / (source.stem + '.disasm.txt')),
                                      'fpu': result['fpu'], 'execution': stats}
        print(f'ARM Pascal {profile}: {len(checks)} layout checks passed', flush=True)
        fixed_out = out / 'fixed'
        result = apc.build(arm_source, units, fixed_out, profile, target=target.name)
        actual, stats = execute_target(fixed_out, arm_source.stem, len(fixed_checks), MARKER, target,
                                       inspect_dtcm=True)
        check(actual, fixed_checks, profile + ' fixed DTCM')
        assert result['fixedDTCMRecord'] == {'address': WINDOW_START, 'bytes': WINDOW_END-WINDOW_START}
        statistics = json.loads((fixed_out / 'build-statistics.json').read_bytes())
        assert statistics['memory']['fixedDTCMRecord'] == result['fixedDTCMRecord']
        assert '240 bytes at 0x2000F000' in (fixed_out / 'build-statistics.md').read_text(encoding='utf-8')
        stores = stats.pop('dtcmWrites')
        zero_stores = [(address, 4, 0) for address in range(WINDOW_START, WINDOW_END, 4)]
        assert stores == zero_stores + [(WINDOW_START, 4, 0xC1102051)], stores
        memory = bytes.fromhex(stats.pop('dtcmWithGuards'))
        expected = b'\xa5'*4 + bytes.fromhex('512010c1') + bytes(WINDOW_END-WINDOW_START-4) + b'\xa5'*4
        assert memory == expected, memory.hex()
        report['armPascalFixed'][profile] = {
            'binSha256': result['sha256'],
            'disasmSha256': native.sizes.sha(fixed_out / (arm_source.stem + '.disasm.txt')),
            'execution': stats, 'startupWrites': len(zero_stores), 'adjacentGuardsStayedA5': True,
        }
        print(f'ARM Pascal {profile}: {len(fixed_checks)} fixed DTCM checks passed', flush=True)
    report['negative'] = reject_wrong_sizes(target)
    assert native.sizes.sha(INPUT) == INPUT_SHA
    (ROOT / 'reports/f767-mainvar-layout.json').write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8'
    )


if __name__ == '__main__':
    main()
