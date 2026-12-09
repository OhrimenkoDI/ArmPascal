"""Compare archived Aero15t uLibProc operations on neutral ARM inputs."""

import json

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.corpus import sha
from compat.goz_window_legacy_math import AERO_ANGLE_FIX, AERO_POSITION_FIX, AERO_SOURCE_SHA
from run_f767_goz_window_legacy_math import (
    CORE, MARKER, POSITION_PROBE, POSITION_RESULTS, collect, sha_records, write,
)
from run_record_strings import native_values


WORK = apc.ROOT / 'build/f767-aero15t-legacy-math'
UNIT = apc.ROOT / 'legacy-snapshots/autonomy-20261206/Aero15t/Libs/uLibProc.mpas'
FIXES = ('aero15t-strtofloat', 'aero15t-vector-real', AERO_ANGLE_FIX, AERO_POSITION_FIX)
NAME = 'Aero15tMathProbe'


def main():
    assert sha(UNIT) == AERO_SOURCE_SHA
    program = POSITION_PROBE.replace('program PositionProbe;', f'program {NAME};')
    program = program.replace('begin\n',
                              '    Dy, Dx, Computed: Real;\nbegin\n'
                              '  Dy := 1.0; Dx := 0.0;\n  Computed := ArcTan2(Dy,Dx);\n', 1)
    source = write(WORK / (NAME + '.mpas'), program)

    legacy.WORK = WORK / 'native'
    compiler = legacy.prepare_native(CORE)
    out, built = legacy.build_native(compiler, CORE, source, [UNIT],
                                     options=('-SSA', '-O11111114'),
                                     libraries=('__Lib_String.emcl', '__Lib_Trigon.emcl'))
    symbols = {row['name']: row['address'] for row in built['symbols']}
    expected_angles = collect((out/(NAME+'.bin')).read_bytes(), symbols['_main'],
                              symbols['_ArcTan2'], native=True)
    assert all(row[-1] == (4, 0) for row in expected_angles)
    expected_positions = native_values(out, built, CORE, compiler, NAME, len(POSITION_RESULTS), MARKER)
    assert expected_positions == POSITION_RESULTS
    listing = (out/(NAME+'.lst')).read_text(encoding='cp1251')
    section = listing.split('_Position:', 1)[1].split('; end of _Position', 1)[0]
    assert 'LDRB' in section and 'CMP' in section

    report = {'nativeSha256': built['sha256'], 'nativeTraceSha256': sha_records(expected_angles),
              'nativeAngleAddress': hex(symbols['_ArcTan2']), 'profiles': {}}
    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(source, [UNIT], out, profile, target=CORE.name, fixes=FIXES)
        symbols = {fields[2]: int(fields[0], 16)
                   for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
                   if len(fields := line.split()) == 3}
        angle, = (address for symbol, address in symbols.items() if symbol.startswith('ULIBPROC_$$_ARCTAN2$'))
        angles = collect((out/(NAME+'.bin')).read_bytes(), symbols['PASCALMAIN'], angle)
        assert angles == expected_angles, next((pair for pair in zip(angles, expected_angles)
                                                if pair[0] != pair[1]), None)
        positions, _ = execute_target(out, NAME, len(POSITION_RESULTS), MARKER, CORE)
        assert positions == expected_positions, positions
        report['profiles'][profile] = {'angleCases': len(angles), 'angleTraceSha256': sha_records(angles),
                                       'positionValues': positions, 'binSha256': result['sha256']}
        print(profile, len(angles), 'atan2 cases and', len(positions), 'Position values', flush=True)
    (WORK/'machine.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
