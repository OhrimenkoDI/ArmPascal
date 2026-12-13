"""Verify H743 signed narrowing after arithmetic, including cancellation above 2**24."""
import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
import compare_targets as legacy
from arm_emulator import execute_target
from run_extended_longint import TARGET, MARKER, oracle, run_vfp
from run_record_strings import native_values

WORK = ROOT/'build/extended-casts'
NAME = 'ExtendedCastProbe'
# All are exactly representable in binary64, including the integer arguments.
CASES = [
    (0.25, 16777217), (-0.25, -16777217), (-16777216.0, 16777217),
    (16777216.0, -16777217), (1.0, 16777217), (1.0, -16777217),
    (0.5, 2147483647), (-0.5, -2147483647),
    (-2147483646.0, 2147483647), (2147483646.0, -2147483647),
    (16777217.75, 0), (-16777217.75, 0), (127.75, 17), (-127.75, -17),
    (0.0, 0), (-1.75, 1),
]
FORMS = ('X + K', 'LongInt(X + K)', 'LongInt((K) + (X))', 'LongInt(X - K)',
         'LongInt(K - X)', 'LongInt(X * K)', 'LongInt(X + X)', 'LongInt((X - 0.25) * 2.0)')


def expected_values():
    result = []
    for x, k in CASES:
        for value in (x+k, x+k, k+x, x-k, k-x, x*k, x+x, (x-0.25)*2):
            result.append(oracle(0, value))
    assert len(result) == len(CASES)*len(FORMS)
    return result


def source(native):
    folder = WORK / ('native-input' if native else 'arm-input')
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / (NAME+'.mpas')
    count = len(CASES)*len(FORMS)
    lines = ['program '+NAME+';', f'var Results: array[0..{count}] of DWord;',
             '    InputValue: Extended;']
    if native:
        lines.append('    Raw: ^DWord;')
    for j, expr in enumerate(FORMS):
        lines.extend([f'function Probe{j}(X: Extended; K: LongInt): LongInt;',
                      f'begin Result := {expr}; end;'])
    lines.append('begin')
    for i, (x, k) in enumerate(CASES):
        low, high = struct.unpack('<II', struct.pack('<d', x))
        if native:
            lines.extend(['  Raw := ^DWord(@InputValue);', f'  Raw^ := \x24{low:08X};',
                          '  inc(Raw);', f'  Raw^ := \x24{high:08X};'])
        else:
            lines.extend([f'  System.PLongWord(@InputValue)^ := \x24{low:08X};',
                          f'  System.PLongWord(System.PtrUInt(@InputValue)+4)^ := \x24{high:08X};'])
        for j in range(len(FORMS)):
            lines.append(f'  Results[{i*len(FORMS)+j}] := DWord(Probe{j}(InputValue, {k}));')
    lines.extend([f'  Results[{count}] := {MARKER};', '  while true do;', 'end.', ''])
    file.write_bytes('\r\n'.join(lines).encode('ascii'))
    return file


def reference(expected):
    rows = {}
    for mode, options in [('control', ()), ('ssa', ('-SSA',))]:
        legacy.WORK = WORK / mode
        compiler = legacy.prepare_native(TARGET)
        out, meta = legacy.build_native(compiler, TARGET, source(True), [], options=options)
        values = native_values(out, meta, TARGET, compiler, NAME, len(expected), MARKER)
        differences = [dict(index=i, actual=a, expected=b)
                       for i, (a, b) in enumerate(zip(values, expected)) if a != b]
        assert len(values) == len(expected)
        assert hashlib.sha256((out/(NAME+'.bin')).read_bytes()).hexdigest() == meta['sha256']
        rows[mode] = dict(sha256=meta['sha256'], differences=differences)
        print(mode, [sum(d['index'] % len(FORMS) == j for d in differences)
                     for j in range(len(FORMS))], flush=True)
    return rows


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    expected = expected_values()
    rows = reference(expected)
    assert not rows['control']['differences'], rows['control']
    path = source(False)
    result = dict(cases=CASES, expressions=FORMS, expected=expected, native=rows,
                  hardwareTested=False, images={})
    for profile in ('debug', 'release'):
        for fpu in ('auto', 'soft'):
            label = profile+'-'+fpu
            out = WORK/label
            built = apc.build(path, [], out, profile, target=TARGET.name, fpu=fpu)
            assert hashlib.sha256((out/(NAME+'.bin')).read_bytes()).hexdigest() == built['sha256']
            code = (out/(NAME+'.disasm.txt')).read_text('ascii').lower()
            operations = ('vadd.f64', 'vsub.f64', 'vmul.f64', 'vcvt.f64.s32', 'vcvt.s32.f64')
            counts = {op: code.count(op) for op in operations}
            if fpu == 'auto':
                assert all(counts.values()), counts
                actual = run_vfp(out, NAME, len(expected))
            else:
                assert not any(counts.values()), counts
                actual, _ = execute_target(out, NAME, len(expected), MARKER, TARGET)
            assert actual == expected, (label, [(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b])
            result['images'][label] = dict(sha256=built['sha256'], passed=len(actual), instructions=counts,
                                           flash=built['flashBytes'], staticRam=built['staticRamBytes'])
            print(label, len(actual), 'matched', flush=True)
    (WORK/'verified.json').write_bytes((json.dumps(result, indent=2)+'\n').encode('ascii'))


if __name__ == '__main__':
    main()
