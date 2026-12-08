"""Compare inferred string lengths and Flash bytes on actual F767 ARM binaries."""

import json
from unittest.mock import patch

import apc
import compare_targets as native
from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject
from compat.targets import get_target
from run_record_layout import observe
from run_record_strings import native_values


WORK = native.ROOT / 'build/named-untyped-string-length'
MARKER = 0x600D0071
TARGET = get_target('STM32F767ZI')
POSITIVE = [('plain', "'GWD20220503'", b'GWD20220503\0'),
            ('split', "'AB'+#0+'CD'", b'ABCD\0'),
            ('leading', "''+#0+'ZE'", b'ZE\0')]


def fixtures(label, expression, raw=b'', *, shadow=False):
    folder = WORK / 'cases' / label / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    entry, owner = folder / 'LiteralProbe.mpas', folder / 'ConstStringSource.mpas'
    unit_source = ('unit ConstStringSource;\nconst MessageText=' + expression
                   + ';\nimplementation\nend.\n')
    count = (len(raw) + 2) if raw else (2 if shadow else 1)
    lines = ['program LiteralProbe;', 'uses ConstStringSource;',
             f'var Results:array[0..{count}] of dword;']
    if raw:
        lines += ['    P:^byte; I:word;']
    if shadow:
        lines += ['procedure ObserveShadow;', 'var MessageText:string[6];',
                  "begin MessageText:='XYZ'; Results[1]:=Length(MessageText); end;"]
    lines += ['begin', '  Results[0]:=Length(MessageText);']
    if shadow:
        lines += ['  ObserveShadow;']
    if raw:
        lines += ['  P:=@MessageText;', f'  Results[{count-1}]:=dword(P);',
                  f'  for I:=1 to {len(raw)} do begin Results[I]:=P^; Inc(P); end;']
    lines += [f'  Results[{count}]:=${MARKER:08X};', '  while true do;', 'end.', '']
    for path, source in [(entry, '\n'.join(lines)), (owner, unit_source)]:
        path.write_bytes(source.replace('\n', '\r\n').encode('ascii'))
    return entry, owner, count


def check(out, entry, values, raw, flash_base):
    expected = [len(raw)-1, *raw]
    assert values[:-1] == expected, values
    address = values[-1]
    offset = address - flash_base
    image = (out / (entry.stem + '.bin')).read_bytes()
    assert 0 <= offset <= len(image)-len(raw), hex(address)
    assert image[offset:offset+len(raw)] == raw, hex(address)
    return {'length': values[0], 'bytes': raw.hex(), 'flashAddress': f'0x{address:08X}',
            'binSha256': native.sizes.sha(out / (entry.stem + '.bin'))}


def native_case(compiler, label, entry, owner):
    with patch.object(native, 'WORK', WORK / 'cases' / label):
        return native.build_native(compiler, TARGET, entry, [owner], libraries=['__Lib_String.emcl'])


def expect_adapter_error(entry, owner, diagnostic):
    paths = [entry, owner]
    sources = [path.read_text(encoding='ascii') for path in paths]
    project = StringProject(sources, paths)
    try:
        translate(sources[0], str(entry), project_string_storage=project)
    except CompatibilityError as error:
        assert 'MP016' in str(error) and diagnostic in str(error), error
        return str(error).split(' MP016: ',1)[-1]
    raise AssertionError('unsupported named literal scope was accepted')


def main():
    with patch.object(native, 'WORK', WORK / 'native-compiler'):
        compiler = native.prepare_native(TARGET)
    report = {'target': TARGET.name, 'hardwareTested': False, 'cases': {}}
    for label, expression, raw in POSITIVE:
        entry, owner, count = fixtures(label, expression, raw)
        out, built = native_case(compiler, label, entry, owner)
        values = native_values(out, built, TARGET, compiler, entry.stem, count, MARKER)
        row = report['cases'][label] = {'mPARM': check(out, entry, values, raw, TARGET.flash_base)}
        for profile in ('debug', 'release'):
            out = WORK / 'cases' / label / profile
            apc.build(entry, [owner], out, profile, target=TARGET.name)
            values, _ = observe(out, entry.stem, count, MARKER, TARGET)
            row[profile] = check(out, entry, values, raw, TARGET.flash_base)
        print(label, 'matches across mPARM, Debug, Release', flush=True)

    for label, expression in [('empty', "''"), ('one', "'Q'")]:
        entry, owner, _ = fixtures(label, expression)
        try:
            native_case(compiler, label, entry, owner)
        except RuntimeError as error:
            diagnostics = [line for line in str(error).splitlines() if 'Incompatible types' in line or 'not applicable' in line]
            assert len(diagnostics) >= 2, error
        else:
            raise AssertionError(f'mPARM accepted {label} literal')
        report['cases'][label] = {'mPARM': diagnostics,
                                  'adapter': expect_adapter_error(entry, owner, 'Length requires')}
    entry, owner, count = fixtures('shadow', POSITIVE[0][1], shadow=True)
    out, built = native_case(compiler, 'shadow', entry, owner)
    values = native_values(out, built, TARGET, compiler, entry.stem, count, MARKER)
    assert values == [11,3], values
    report['cases']['shadow'] = {'mPARM': values, 'adapter': expect_adapter_error(entry, owner, 'shadowed')}
    destination = native.ROOT / 'reports/named-literal-length-tests.json'
    destination.write_text(json.dumps(report,indent=2)+'\n', encoding='utf-8')
    print(destination, flush=True)


if __name__ == '__main__':
    main()
