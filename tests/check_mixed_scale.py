"""Verify mixed binary64 and unsigned scale factors before signed truncation."""
import argparse
import json
import math
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
import apc
from arm_emulator import execute_target
import run_extended_longint as vfp
from compat.targets import get_target

NAME = 'MixedScale'
MARKER = vfp.MARKER
CASES = [(x, k) for k in (0, 1, 10, 1000000, 2147483648, 4294967295)
         for x in (0.0, 0.125, -0.125, 0.5, -0.5, 1.75, -1.75, 12.25, -12.25)]


def program():
    lines = [f'program {NAME};', f'var Results: array[0..{len(CASES)}] of DWord;',
             'function ScaleValue(X:Extended; K:DWord):LongInt;',
             'var Y:LongInt; Factor:DWord;',
             'begin Factor:=K;',
             '  if X>=0.0 then Y:=X*Factor+0.5 else Y:=X*Factor-0.5;',
             '  Result:=Y;', 'end;', 'begin']
    for i, (x, k) in enumerate(CASES):
        lines.append(f'  Results[{i}]:=DWord(ScaleValue({x},$' + f'{k:08X}));')
    lines += ['  Results['+str(len(CASES))+']:='+str(MARKER)+';', '  while true do;', 'end.', '']
    return '\r\n'.join(lines).encode('ascii')


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mparm-copy', action='store_true')
    args = parser.parse_args()
    target = get_target('STM32H743VI')
    root = Path(tempfile.mkdtemp(prefix='mixed-scale-', dir=ROOT/'build'))
    print(root, flush=True)
    source = root/(NAME+'.mpas')
    source.write_bytes(program())
    oracle = [min(2**31-1, max(-2**31, math.trunc(x*k+(0.5 if x >= 0 else -0.5)))) & 0xffffffff
              for x, k in CASES]
    report = dict(oracle=oracle, hardwareTested=False)
    if args.mparm_copy:
        import compare_targets as native
        from run_record_strings import native_values
        native.WORK = root/'native'
        compiler = native.prepare_native(target)
        out, image = native.build_native(compiler, target, source, [], options=('-SSA','-O11111114'))
        values = native_values(out, image, target, compiler, NAME, len(CASES), MARKER)
        print('mPARM', len(values), flush=True)
        assert values == oracle, [(c, a, b) for c,a,b in zip(CASES, values, oracle) if a != b]
        report['legacy'] = image['sha256']
    for mode in ('debug', 'release'):
        for fpu in ('auto', 'soft'):
            out = root/(mode+'-'+fpu)
            built = apc.build(source, [], out, mode, target=target.name, fpu=fpu)
            code = (out/(NAME+'.disasm.txt')).read_text('ascii').lower()
            for instruction in ('vcvt.f64.u32', 'vmul.f64', 'vcvt.s32.f64'):
                assert (instruction in code) == (fpu == 'auto'), instruction
            if fpu == 'auto':
                values = vfp.run_vfp(out, NAME, len(CASES))
                model = 'Cortex-A15 Thumb VFP'
            else:
                values, stats = execute_target(out, NAME, len(CASES), MARKER, target)
                assert not stats['mmio']
                model = 'Cortex-M7 soft'
            assert values == oracle, [(c,a,b) for c,a,b in zip(CASES, values, oracle) if a != b]
            report[out.name] = dict(sha256=built['sha256'], model=model)
    (root/'verified.json').write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
