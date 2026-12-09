"""Build the normalized Shuttle LoadPG in Debug and Release and check its call."""

import json
from pathlib import Path
from unittest.mock import patch

import apc
import arm_emulator as arm
from audit_goz_shuttle_loadpg import CASES, LISTING, LISTING_SHA, PROJECT, SOURCE, archive_bytes, execute, source_sites
from audit_shuttle_mainvar import TARGET
from compat.corpus import sha, verify_snapshot
from compat.fixes import prepare_fixed_sources
from compat.frontend import CompatibilityError
from compat.goz_shuttle_dtcm import PROFILE
from compat.goz_shuttle_loadpg import FIX, routine_bounds
from compat.project import read_source
from run_goz_shuttle_dtcm_profile import INCLUDES, write_fixture
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ


WORK = Path(__file__).resolve().parents[1] / 'build/f767-shuttle-loadpg'
MAIN_STATUS, ALL_BITS = 0xA55AFFFF, 0xC33C3333
START, STOP, MARKER = 0x39200000, 0x39210000, 0x600D00B9


def fixture():
    source, _ = read_source(SOURCE)
    start, _, end = routine_bounds(source)
    (normalized,), _, applied = prepare_fixed_sources([SOURCE], [source], [FIX])
    declaration = normalized[start:end + 4].replace('\r\n', '\n')
    assert declaration.rstrip().endswith('end;') and len(applied) == 1
    entry = WORK / 'inputs/ShuttleLoadPGStateProbe.mpas'
    entry.parent.mkdir(parents=True, exist_ok=True)
    lines = ['program ShuttleLoadPGProbe;', 'var MainStatus,AllBits:DWord;',
             f'    Results:array[0..{len(CASES)*4+2}] of DWord;', declaration,
             'begin', f'  MainStatus := ${MAIN_STATUS:08X};', f'  AllBits := ${ALL_BITS:08X};']
    expected = []
    for i, dval in enumerate(CASES):
        lines.extend([f'  Results[{4*i}] := ${START+i:08X};', f'  LoadPG({dval});',
                      f'  Results[{4*i+1}] := ${STOP+i:08X};',
                      f'  Results[{4*i+2}] := MainStatus;', f'  Results[{4*i+3}] := AllBits;'])
        expected.extend((START+i, STOP+i, MAIN_STATUS, ALL_BITS))
    lines.extend((f'  Results[{len(expected)}] := DWord(@MainStatus);',
                  f'  Results[{len(expected)+1}] := DWord(@AllBits);',
                  f'  Results[{len(expected)+2}] := ${MARKER:08X};', '  while true do;', 'end.', ''))
    write_fixture(entry, '\n'.join(lines))
    return entry, expected


def run_profile(entry, expected, profile):
    out = WORK / profile
    result = apc.build(entry, [], out, profile, target=TARGET.name)
    program = Path(result['elf']).stem
    symbols = (out / (program + '.symbols.txt')).read_text().splitlines()

    def resolve(name):
        address, = (int(parts[0], 16) for line in symbols
                    if len(parts := line.split()) == 3 and parts[2].endswith('_$$_' + name.upper()))
        return address

    results = resolve('Results')
    procedure = resolve('LoadPG$Word')
    watched = [resolve('MainStatus'), resolve('AllBits')]
    starts = {results + 16*i: START+i for i in range(len(CASES))}
    ends = {address + 4: marker - START + STOP for address, marker in starts.items()}
    factory = arm.Uc
    watch_trace, calls = [], []

    def watch(*args):
        cpu = factory(*args)
        emulate = cpu.emu_start
        active = False

        def observe(_cpu, access, addr, width, value, _):
            nonlocal active
            if access != UC_MEM_READ and width == 4:
                if starts.get(addr) == value:
                    active = True
                if ends.get(addr) == value:
                    active = False
            if active and (any(addr < cell+4 and addr+width > cell for cell in watched)
                           or 0x40000000 <= addr < 0x60000000 or 0xE0000000 <= addr < 0xF0000000):
                watch_trace.append((access, addr, width, value))

        def instruction(_cpu, pc, _width, _):
            if pc == procedure and active:
                calls.append(pc)

        def start(*args, **kwargs):
            cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe)
            cpu.hook_add(UC_HOOK_CODE, instruction)
            return emulate(*args, **kwargs)

        cpu.emu_start = start
        return cpu

    with patch.object(arm, 'Uc', watch):
        values, _ = arm.execute_target(out, program, len(expected) + len(watched), MARKER, TARGET)
    assert values == expected + watched and not watch_trace, (profile, values, watch_trace)
    assert len(calls) == len(CASES), (profile, calls)
    return {'binSha256': result['sha256'], 'calls': len(calls), 'values': values,
            'observedFlagOrMmioAccesses': watch_trace, 'disasmSha256': sha(out / (program + '.disasm.txt'))}


def import_project():
    fixes = ['ether-address-copies', FIX]
    try:
        result = apc.build(PROJECT / 'G3D.mppar', [], WORK / 'full-project', 'release',
                           include_dirs=[INCLUDES], fixes=fixes, dtcm_layout=PROFILE)
    except CompatibilityError as error:
        original_obstacle = (Path(error.path).name == SOURCE.name and error.line in source_sites())
        assert not original_obstacle, str(error)
        return str(error).replace(str(PROJECT), '$SNAPSHOT')
    return f'Full Shuttle build succeeded: {result["sha256"]}'


def main():
    before = [verify_snapshot(path) for path in (PROJECT, INCLUDES)]
    raw = archive_bytes()
    entry, expected = fixture()
    report = {'sourceSha256': sha(SOURCE), 'listingSha256': LISTING_SHA, 'fixtureSha256': sha(entry),
              'unreachableStores': source_sites(), 'archive': [execute(raw, dval) for dval in CASES],
              'profiles': {profile: run_profile(entry, expected, profile) for profile in ('debug', 'release')},
              'projectDiagnostic': import_project(), 'hardwareTested': False}
    assert [verify_snapshot(path) for path in (PROJECT, INCLUDES)] == before
    assert sha(LISTING) == LISTING_SHA and sha(SOURCE) == report['sourceSha256']
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(report['projectDiagnostic'])


if __name__ == '__main__':
    main()
