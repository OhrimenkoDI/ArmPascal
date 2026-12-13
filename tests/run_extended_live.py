"""H743: live binary64 and signed locals, VAR updates, shadowing and mixed casts."""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
import compare_targets as legacy
from run_record_layout import observe
from run_extended_longint import TARGET, MARKER, run_vfp
from run_record_strings import native_values

NAME = 'ExtendedLiveProbe'
WORK = ROOT/'build/extended-live'
WIDTH = 24
STEPS = 64
# Quarter units near +/- 2**24 expose any accidental spill through Single.
SEEDS = (3, 77, -20, 16777216, -16777216, 3)


def expected():
    # Keep quarter units as integers. No floating point arithmetic is needed.
    out = []
    for seed in SEEDS:
        quarters = [4*seed+i+1 for i in range(WIDTH)]
        numbers = [16777217+seed+2*i for i in range(WIDTH)]
        for step in range(STEPS):
            quarters[(step*5) % WIDTH] += 1
            numbers[(step*7) % WIDTH] += step+1
            quarters[(step*5+1) % WIDTH] += 2
            numbers[(step*7+1) % WIDTH] -= 1
        for q, n in zip(quarters, numbers):
            out.extend((q, n, q+4*n, q+n))
    out.extend((403, 1111, STEPS*len(SEEDS)))
    return [v & 0xffffffff for v in out]


def source(count):
    path = WORK/'input'/(NAME+'.mpas')
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ['program '+NAME+';', f'var Results: array[0..{count}] of DWord;',
             '    PosLive, CallsLive: Word;',
             '    Frac0: Extended; Num0: LongInt;',
             'procedure SaveLive(DataLive: LongInt);',
             'begin Results[PosLive]:=DWord(DataLive); Inc(PosLive); end;',
             'procedure LeafLive(var ValueLive: Extended; var IntLive: LongInt; DeltaLive: LongInt);',
             'var Frac0: Extended; Num0: LongInt;',
             'begin',
             '  Frac0 := ValueLive + 0.25;',
             '  Num0 := IntLive + DeltaLive;',
             '  ValueLive := Frac0; IntLive := Num0;',
             '  Inc(CallsLive);',
             'end;',
             'procedure PassLive(var ValueLive: Extended; var IntLive: LongInt; DeltaLive: LongInt);',
             'begin LeafLive(ValueLive, IntLive, DeltaLive); end;',
             'procedure HoldLive(BaseLive: Extended; SeedLive: LongInt);',
             'var '+', '.join('Frac'+str(i) for i in range(WIDTH))+': Extended;',
             '    '+', '.join('Num'+str(i) for i in range(WIDTH))+': LongInt;',
             'begin']
    for i in range(WIDTH):
        lines += [f'  Frac{i} := BaseLive + {(i+1)/4};',
                  f'  Num{i} := SeedLive + {16777217+2*i};']
    for step in range(STEPS):
        a, b = (step*5) % WIDTH, (step*7) % WIDTH
        c, d = (a+1) % WIDTH, (b+1) % WIDTH
        lines += [f'  PassLive(Frac{a}, Num{b}, {step+1});',
                  f'  Frac{c} := Frac{c} + 0.5;', f'  Num{d} := Num{d} - 1;']
    for i in range(WIDTH):
        lines += [f'  SaveLive(LongInt(Frac{i} * 4.0));', f'  SaveLive(Num{i});',
                  f'  SaveLive(LongInt((Frac{i} + Num{i}) * 4.0));',
                  f'  SaveLive(LongInt(Frac{i} * 4.0 + Num{i}));']
    lines += ['end;', 'begin', '  PosLive:=0; CallsLive:=0;',
              '  Frac0:=100.75; Num0:=1111;']
    lines += [f'  HoldLive({seed}.0, {seed});' for seed in SEEDS]
    lines += ['  SaveLive(LongInt(Frac0 * 4.0)); SaveLive(Num0); SaveLive(CallsLive);',
              f'  Results[{count}]:={MARKER};', '  while true do;', 'end.', '']
    path.write_bytes('\r\n'.join(lines).encode('ascii'))
    return path


def native_control(path, reference):
    results = {}
    for mode, flags in [('control', ()), ('ssa', ('-SSA',))]:
        legacy.WORK = WORK / mode
        compiler = legacy.prepare_native(TARGET)
        out, meta = legacy.build_native(compiler, TARGET, path, [], options=flags)
        values = native_values(out, meta, TARGET, compiler, NAME, len(reference), MARKER)
        assert hashlib.sha256((out/(NAME+'.bin')).read_bytes()).hexdigest() == meta['sha256']
        assert len(values) == len(reference)
        differences = [dict(index=i, actual=a, expected=b)
                       for i, (a, b) in enumerate(zip(values, reference)) if a != b]
        results[mode] = dict(sha256=meta['sha256'], differences=differences)
        print(mode, len(differences), differences[:3], flush=True)
    return results


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    reference = expected()
    path = source(len(reference))
    report = dict(sourceSha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  localPairs=WIDTH, updates=STEPS, seeds=SEEDS, expected=reference,
                  native=native_control(path, reference), images={}, hardwareTested=False)
    expected_calls = dict(HOLDLIVE=len(SEEDS), PASSLIVE=STEPS*len(SEEDS),
                          LEAFLIVE=STEPS*len(SEEDS), SAVELIVE=len(reference))
    for profile in ('debug', 'release'):
        for fpu in ('auto', 'soft'):
            label = profile+'-'+fpu
            out = WORK/label
            built = apc.build(path, [], out, profile, target=TARGET.name, fpu=fpu)
            assert hashlib.sha256((out/(NAME+'.bin')).read_bytes()).hexdigest() == built['sha256']
            code = (out/(NAME+'.disasm.txt')).read_text('ascii')
            watch = tuple('_$$_'+key+'$' for key in expected_calls)
            if fpu == 'auto':
                actual, stats = run_vfp(out, NAME, len(reference), watch_symbols=watch)
            else:
                actual, stats = observe(out, NAME, len(reference), MARKER, TARGET, watch_symbols=watch)
                assert not stats['unalignedRamAccesses']
            assert actual == reference, (label, [(i,a,b) for i,(a,b) in enumerate(zip(actual,reference))
                                                  if a != b][:10])
            calls = {}
            sites = {}
            for stem, expected_count in expected_calls.items():
                symbol, = [s for s in stats['watchedCalls'] if '_$$_'+stem+'$' in s]
                calls[stem] = stats['watchedCalls'][symbol]
                assert calls[stem] == expected_count, (label, stem, calls)
                sites[stem] = len(re.findall(r'\bbl\s+\w+ <'+re.escape(symbol)+'>', code))
            assert sites == dict(HOLDLIVE=len(SEEDS), PASSLIVE=STEPS, LEAFLIVE=1,
                                 SAVELIVE=WIDTH*4+3), (label, sites)
            for op in ('vadd.f64', 'vmul.f64', 'vcvt.f64.s32', 'vcvt.s32.f64'):
                assert (op in code) == (fpu == 'auto'), (label, op)
            stack = stats['observedStackBytes']
            report['images'][label] = dict(passed=len(actual), sha256=built['sha256'],
                flash=built['flashBytes'], staticRam=built['staticRamBytes'],
                observedStackBytes=stack, calls=calls, callSites=sites)
            print(label, len(actual), 'matched, stack', stack, flush=True)
    (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode('ascii'))


if __name__ == '__main__':
    main()
