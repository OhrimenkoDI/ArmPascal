"""Exercise the explicit Shuttle fixed layout through the compiler and startup."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from unittest.mock import patch

import apc
from arm_emulator import execute_target
from audit_shuttle_mainvar import PROJECT, TARGET
from compat.corpus import sha, verify_snapshot
from compat.frontend import CompatibilityError
from compat.goz_shuttle_dtcm import OVERLAYS, PROFILE, RECORD_BYTES, WINDOW_END, WINDOW_START
from test_goz_shuttle_dtcm import declarations


ROOT = Path(__file__).resolve().parents[1]
INCLUDES = ROOT / 'legacy-snapshots/include-dependencies/2a0aa9370b00a96b'
WORK = ROOT / 'build/f767-shuttle-mainvar-profile'
MARKER = 0x600D00AE
WIDTHS = {'byte': 1, 'word': 2, 'integer': 2, 'dword': 4}


def write_fixture(path, source):
    data = source.replace('\n', '\r\n').encode('ascii')
    if path.exists():
        assert path.read_bytes() == data, path
    else:
        path.write_bytes(data)


def fixtures():
    folder = WORK / 'inputs'
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / 'ShuttleDTCMStartup.mpas'
    owner, aliases = tuple(folder / (name + '.mpas') for name in ('uMainVar', 'uPerf'))
    for path, body in zip((owner, aliases), declarations(), strict=True):
        write_fixture(path, body)
    expected, writes, statements = [], [], []

    def read(expression, value):
        statements.append(f'  Results[{len(expected)}] := {expression};')
        expected.append(value)

    read('DWord(@uMainVar.MainVar)', WINDOW_START)
    read('SizeOf(uMainVar.MainVar)', RECORD_BYTES)
    for name in OVERLAYS:
        read(f'DWord(uPerf.{name})', 0)
    read('DWord(uMainVar.MainVar.ArStar[49].Mass)', 0)
    main_status = 0
    for index, (name, (offset, kind)) in enumerate(OVERLAYS.items()):
        width = WIDTHS[kind]
        if kind == 'dword':
            value = 0x35000100 + index
        elif kind == 'integer':
            value = -1060 - index
        elif kind == 'byte':
            value = 0x7B
        else:
            value = 0xE100 + index
        literal = str(value) if value < 0 else f'${value:0{width*2}X}'
        statements.append(f'  uPerf.{name} := {literal};')
        writes.append((WINDOW_START + offset, width, value & ((1 << (width * 8)) - 1)))
        if name == 'mainstatus':
            main_status = value
        if name == 'ssafetyfailure':
            read('uMainVar.MainVar.MainStatus', (main_status & 0x00FFFFFF) | (value << 24))
        else:
            read(f'DWord(uMainVar.MainVar.{name})', value & 0xFFFFFFFF)
    statements.append('  uMainVar.MainVar.OutProg := $A5A51234;')
    writes.append((WINDOW_START + 24, 4, 0xA5A51234))
    read('uPerf.OutProg', 0xA5A51234)
    statements.append('  uMainVar.MainVar.ArStar[49].Mass := 1.0;')
    writes.append((WINDOW_END - 4, 4, 0x3F800000))
    read('DWord(uMainVar.MainVar.ArStar[49].Mass)', 0x3F800000)
    write_fixture(source, '\n'.join(['program ShuttleDTCMStartup;', 'uses uMainVar, uPerf;',
                  f'var Results: array[0..{len(expected)}] of DWord;', 'begin', *statements,
                  f'  Results[{len(expected)}] := ${MARKER:08X};', '  while true do;', 'end.', '']))
    return source, (owner, aliases), expected, writes


def import_project(minimum_line=227):
    snapshots = [verify_snapshot(path) for path in (PROJECT, INCLUDES)]
    try:
        apc.build(PROJECT / 'G3D.mppar', [], WORK / 'full-project', 'release',
                  include_dirs=[INCLUDES], fixes=['ether-address-copies'], dtcm_layout=PROFILE)
    except CompatibilityError as error:
        diagnostic = str(error).replace(str(PROJECT), '$SNAPSHOT')
        assert error.code == 'MP022' and Path(error.path).name == 'uTranslate.mpas' and error.line >= minimum_line, diagnostic
    else:
        raise AssertionError('Expected the next still-unsupported imported fixed bit in uTranslate')
    assert snapshots == [verify_snapshot(path) for path in (PROJECT, INCLUDES)]
    return diagnostic


def run():
    snapshot = verify_snapshot(PROJECT)
    source, units, expected, writes = fixtures()
    hashes = {path.name: sha(path) for path in (source, *units)}
    expected_stores = [(address, 4, 0) for address in range(WINDOW_START, WINDOW_END, 4)] + writes
    final_memory = bytearray(b'\xA5'*4 + bytes(RECORD_BYTES) + b'\xA5'*4)
    for address, width, value in writes:
        start = address - WINDOW_START + 4
        final_memory[start:start+width] = value.to_bytes(width, 'little')
    results = {'hardwareTested': False, 'sourceSha256': hashes, 'profiles': {}}
    for profile in ('debug', 'release'):
        out = WORK / profile
        with redirect_stdout(StringIO()) as build_log:
            status = apc.main(['build', str(source), *[value for unit in units for value in ('--unit', str(unit))],
                               '--output', str(out), '--target', TARGET.name, '--profile', profile,
                               '--dtcm-layout', PROFILE])
        assert status == 0, build_log.getvalue()
        result = json.loads((out / 'build-result.json').read_text(encoding='utf-8'))
        statistics = json.loads((out / 'build-statistics.json').read_text(encoding='utf-8'))
        info = {'address': WINDOW_START, 'bytes': RECORD_BYTES}
        assert result['fixedDTCMRecord'] == statistics['memory']['fixedDTCMRecord'] == info
        assert result['dtcmLayout'] == PROFILE
        assert f'{RECORD_BYTES:,} bytes at 0x{WINDOW_START:08X}' in (out / 'build-statistics.md').read_text(encoding='utf-8')
        with patch('compat.absolute_ram.WINDOW_START', WINDOW_START), patch('compat.absolute_ram.WINDOW_END', WINDOW_END):
            values, trace = execute_target(out, source.stem, len(expected), MARKER, TARGET, inspect_dtcm=True)
        assert values == expected, (profile, values, expected)
        assert trace['dtcmWrites'] == expected_stores
        assert bytes.fromhex(trace['dtcmWithGuards']) == final_memory
        results['profiles'][profile] = {'binSha256': result['sha256'], 'values': values,
            'startupWordStores': len(range(WINDOW_START, WINDOW_END, 4)), 'programWrites': writes,
            'disasmSha256': sha(out / (source.stem + '.disasm.txt'))}
    try:
        apc.build(source, units, WORK / 'normal-layout-rejected', 'release', target=TARGET.name)
    except RuntimeError as error:
        assert 'MP006: Fixed DTCM record must fill the 240-byte application window' in str(error), error
    else:
        raise AssertionError('The normal layout accepted a 1060-byte record without explicit selection')
    results['defaultGuard'] = 'MP006: Fixed DTCM record must fill the 240-byte application window'
    results['projectDiagnostic'] = import_project()
    assert verify_snapshot(PROJECT) == snapshot and hashes == {path.name: sha(path) for path in (source, *units)}
    (WORK / 'results.json').write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
    print(len(expected), 'values and 265 exact startup stores per profile')


if __name__ == '__main__':
    run()
