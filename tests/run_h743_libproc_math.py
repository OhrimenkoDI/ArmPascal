"""Run the pinned H743 uLibProc Angle and Position in Cortex-M7."""

import argparse
import json
import math
from pathlib import Path

import apc
from compat.goz_window_legacy_math import H743_FIX
from compat.h743_legacy_double import DIGEST, FIX, TARGET
from compat.targets import get_target
from run_f767_goz_window_legacy_math import (
    MARKER, POSITION_PROBE, POSITION_RESULTS, collect, f32, sha, sha_records, write,
)
from run_record_layout import execute_target

WORK = apc.ROOT / 'build/h743-libproc-math'
CORE = get_target(TARGET)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('unit', type=Path)
    args = parser.parse_args()
    unit = args.unit.resolve()
    assert sha(unit) == DIGEST
    program = POSITION_PROBE.replace('program PositionProbe;', 'program H743LibProcMath;')
    program = program.replace(
        'begin\n',
        'Dy, Dx, Computed: Real;\nbegin\n'
        '  Dy := 1.0; Dx := 0.0;\n'
        '  Computed := ArcTan2(Dy,Dx);\n',
        1,
    )
    source = write(WORK / 'H743LibProcMath.mpas', program)
    traces = {}
    report = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        built = apc.build(source, [unit], out, profile, target=TARGET, fixes=(FIX, H743_FIX))
        name = source.stem
        symbols = {parts[2]: int(parts[0], 16)
                   for line in (out / (name + '.symbols.txt')).read_text().splitlines()
                   if len(parts := line.split()) == 3}
        angle, = (value for key, value in symbols.items() if key.startswith('ULIBPROC_$$_ARCTAN2$'))
        rows = collect((out / (name + '.bin')).read_bytes(), symbols['PASCALMAIN'], angle, core=CORE)
        assert all(row[-1] == (4, 0) for row in rows)
        ordinary = [row for row in rows if row[0] == 0 and
                    all(0.125 <= abs(f32(bits)) <= 2.0 for bits in row[1:3])]
        error = max(abs(f32(value) - math.atan2(f32(dy), f32(dx)))
                    for _, dy, dx, value, _, _ in ordinary)
        assert len(ordinary) == 64 and error < 1e-6
        values, _ = execute_target(out, name, len(POSITION_RESULTS), MARKER, CORE)
        assert values == POSITION_RESULTS, values
        traces[profile] = rows
        report[profile] = {'angleCases': len(rows), 'maxOrdinaryErrorRadians': error,
                           'positionResults': values, 'traceSha256': sha_records(rows),
                           'binSha256': built['sha256']}
        print(profile, len(rows), 'atan2 cases and', len(values), 'Position values', flush=True)
    assert traces['debug'] == traces['release']
    assert sha(unit) == DIGEST
    (WORK / 'machine.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
