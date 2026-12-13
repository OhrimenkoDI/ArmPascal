"""F401CC signed binary64 conversion with production lowering and an independent oracle."""
import hashlib
import json
from pathlib import Path
import re
import struct
import shutil
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
import compare_targets as legacy
import run_extended_arguments as arguments
import run_extended_call_math as arithmetic
import run_extended_casts as casts
import run_extended_chain as chain
import run_extended_live as live
import run_extended_longint as scalar
import run_extended_returns as returns
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values

WORK = ROOT/'build/f401-signed'
TARGET = get_target('STM32F401CC')
SUITES = (scalar, arguments, returns, arithmetic, casts, chain, live)
OPTIONS = {'control': (), 'ssa': ('-SSA',), 'opt': ('-O11111114',),
           'optimized': ('-SSA', '-O11111114')}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected(suite):
    if suite is live:
        return live.expected()
    if suite is not scalar:
        return suite.expected_values()
    result = []
    for bits in scalar.BITS:
        x, = struct.unpack('<d', struct.pack('<Q', bits))
        result.extend(scalar.oracle(bits, y) for y in (x, x, x/2))
    return result


def sources(suite, count):
    if suite is live:
        path = suite.source(count)
        return path, path
    return suite.source(False), suite.source(True)


def original(compiler, path, suite, reference, mode, manifest):
    # mPARM writes some .emcl files in its own Uses directory. Start each
    # run with the same bytes from our never-executed local reference copy.
    pristine = WORK/'pristine/compiler'
    for name, digest in manifest.items():
        dest = compiler/name
        if sha(dest) != digest:
            shutil.copy2(pristine/name, dest)
        assert sha(dest) == digest
    with patch.object(legacy, 'WORK', WORK/'native'/suite.NAME/mode):
        out, meta = legacy.build_native(compiler, TARGET, path, [], options=OPTIONS[mode])
    assert sha(out/(suite.NAME+'.bin')) == meta['sha256']
    actual = native_values(out, meta, TARGET, compiler, suite.NAME, len(reference), suite.MARKER)
    diff = [dict(index=i, actual=a, expected=b)
            for i, (a, b) in enumerate(zip(actual, reference, strict=True)) if a != b]
    return dict(sha256=meta['sha256'], flash=meta['flashBinBytes'], ram=meta['staticRamBytes'],
                inputsBefore=manifest, changedAfter={key: digest for key, digest in meta['inputHashes'].items()
                                                     if digest != manifest[key]}, differences=diff)


def reference_run():
    result = {}
    with patch.object(legacy, 'WORK', WORK/'pristine'):
        pristine = legacy.prepare_native(TARGET)
    device, folder, libs = legacy.native_config(TARGET)
    names = ['mPARM.exe', 'Defs/'+device+'.mlk', 'Defs/'+device+'.mpas',
             *['Uses/'+folder+'/'+lib for lib in libs]]
    manifest = {str(Path(name)): sha(pristine/name) for name in names}
    with patch.object(legacy, 'WORK', WORK/'native'):
        compiler = legacy.prepare_native(TARGET)
    for suite in SUITES:
        reference = expected(suite)
        with patch.object(suite, 'WORK', WORK/'inputs'/suite.NAME):
            _, path = sources(suite, len(reference))
        rows = {}
        for mode in OPTIONS:
            row = original(compiler, path, suite, reference, mode, manifest)
            rows[mode] = row
            print(suite.NAME, mode, len(row['differences']), flush=True)
        result[suite.NAME] = dict(source=sha(path), checks=len(reference), modes=rows)
    (WORK/'native.json').write_bytes((json.dumps(result, indent=2)+'\n').encode('ascii'))
    return result


def trace(suite, out, fpu, reference):
    """Compare every observed conversion and preserved argument, including quiet NaN bits."""
    counts = dict(ECHOVALUE=2, SHIFTVALUE=2, NARROWVALUE=1, MIKROTRUNCEXTENDEDTOSIGNED=4)
    if suite is chain:
        counts.update(ECHOVALUE=5, SHIFTVALUE=4)
    args, events = [], []
    actual, sites, observed = returns.execute(
        out, fpu, len(reference), suite.NAME, shift_inputs=args, call_counts=counts,
        events=events, target=TARGET)
    echo, shift, parameters = [], [], []
    for bits in suite.INPUTS:
        x, = struct.unpack('<d', struct.pack('<Q', bits))
        first = chain.as_bits(x+17)
        if suite is chain:
            quarter = chain.as_bits(x+0.25)
            echo.extend((bits, quarter, quarter, first, first))
            shift.extend((first, first, chain.as_bits((x+17)+17), first))
            parameters.extend(((bits, 17), (bits, 17), (first, 17), (bits, 17)))
        elif suite is arithmetic:
            echo.extend((bits, first))
            shift.extend((chain.as_bits(x*x+17), chain.as_bits((x+0.25)+17)))
            parameters.extend(((chain.as_bits(x*x), 17), (chain.as_bits(x+0.25), 17)))
        else:
            echo.extend((bits, bits))
            shift.extend((first, first))
            parameters.extend(((bits, 17), (bits, 17)))
    expected_regs = dict(ECHOVALUE=echo, SHIFTVALUE=shift, NARROWVALUE=reference[::5],
                         MIKROTRUNCEXTENDEDTOSIGNED=[v for i, v in enumerate(reference) if i % 5 != 4])
    assert args == parameters, (suite.NAME, 'arguments', args[:4])
    assert observed == expected_regs, (suite.NAME, 'returns')
    if suite is chain:
        labels = dict(E='ECHOVALUE', S='SHIFTVALUE', T='MIKROTRUNCEXTENDEDTOSIGNED', N='NARROWVALUE')
        assert events == [labels[key] for key in 'ESTNEETSESTSET']*len(suite.INPUTS)
    return actual, dict(returns=len(events), argumentPairs=len(args), sites=len(sites))


def arm_image(suite, source, reference, profile, fpu):
    out = WORK/'images'/suite.NAME/(profile+'-'+fpu)
    result = apc.build(source, [], out, profile, target=TARGET.name, fpu=fpu)
    assert result['target'] == TARGET.name
    assert result['fpu'] == ('FPV4_S16' if fpu == 'auto' else 'SOFT')
    assert result['compilerSha256'] == result['rtlCompilerSha256']
    assert sha(out/(suite.NAME+'.bin')) == result['sha256']
    code = (out/(suite.NAME+'.disasm.txt')).read_text('ascii')
    assert re.search(r'\bbl\s+\w+ <[^>]*MIKROTRUNCEXTENDEDTOSIGNED\$', code)
    # The signed helper internally uses unsigned magnitude. Inspect user-level casts here.
    translated = (out/'generated'/(suite.NAME+'.pas')).read_text('ascii')
    assert 'MikroTruncExtendedToUnsigned' not in translated
    assert not re.search(r'\bv\w+(?:\.\w+)?\.f64\b', code)
    if suite in (returns, chain, arithmetic):
        values, stats = trace(suite, out, fpu, reference)
    else:
        values, _ = execute_target(out, suite.NAME, len(reference), suite.MARKER, TARGET,
                                   instruction_limit=3000000)
        stats = {}
    assert values == reference, (suite.NAME, profile, fpu, [(i, a, b) for i, (a, b) in
                                 enumerate(zip(values, reference, strict=True)) if a != b][:5])
    return dict(sha256=result['sha256'], checks=len(values), flash=result['flashBytes'],
                ram=result['staticRamBytes'], compiler=result['compilerSha256'],
                rtl=result['rtlFingerprint'], **stats)


def check_images():
    result = {}
    for suite in SUITES:
        reference = expected(suite)
        folder = WORK/'inputs'/suite.NAME
        with patch.object(suite, 'WORK', folder):
            path, _ = sources(suite, len(reference))
        rows = {}
        for profile in ('debug', 'release'):
            for fpu in ('auto', 'soft'):
                print(suite.NAME, profile, fpu, flush=True)
                rows[profile+'-'+fpu] = arm_image(suite, path, reference, profile, fpu)
        result[suite.NAME] = dict(source=sha(path), expected=reference, images=rows)
    return result


def negative_tests():
    folder = WORK/'negative'
    folder.mkdir(parents=True, exist_ok=True)
    cases = {
        'Reference': ('procedure Save(var V:LongInt);\nbegin V:=7;end;\nbegin\n  Save(X);', 'Call by var', 6),
        'ResultReference': ('function Echo(V:Extended):Extended;\nbegin Result:=V;end;\n'
                            'procedure Save(var V:LongInt);\nbegin V:=7;end;\nbegin\n  Save(Echo(X));',
                            'Call by var', 8),
        # Direct unsigned assignments now have positive coverage in run_f401_unsigned.
        'ByteReference': ('procedure Save(var V:Byte);\nbegin V:=7;end;\nbegin\n  Save(X);', 'Call by var', 6),
        'WordReference': ('procedure Save(var V:Word);\nbegin V:=7;end;\nbegin\n  Save(X);', 'Call by var', 6),
        'DWordReference': ('procedure Save(var V:DWord);\nbegin V:=7;end;\nbegin\n  Save(X);', 'Call by var', 6),
    }
    diagnostics = {}
    for tag, (body, message, line) in cases.items():
        name = 'Reject'+tag
        path = folder/(name+'.mpas')
        src = f'program {name};\nvar X:Extended; Small:Byte; Larger:Word; Wide:DWord;\n{body}\nend.\n'
        path.write_bytes(src.replace('\n', '\r\n').encode('ascii'))
        for profile in ('debug', 'release'):
            out = folder/tag/profile
            try:
                apc.build(path, [], out, profile, target=TARGET.name)
            except RuntimeError as err:
                first = str(err).splitlines()[0]
                assert first.startswith(f'{path}({line},') and message in first, first
                assert not (out/'build-result.json').exists()
                diagnostics[tag+'-'+profile] = first.replace(str(path), path.name)
            else:
                raise AssertionError('Unexpected success: '+tag)
    return diagnostics


def check_native(native):
    # SD34 and SD35: compare with the oracle, never adopt these results as expected values.
    for suite in SUITES:
        ref = expected(suite)
        for option in OPTIONS:
            observed = native[suite.NAME]['modes'][option]['differences']
            known = []
            if suite is arithmetic:
                i = suite.INPUTS.index(0xfff8000000000042)*len(suite.COLUMNS)
                known = [dict(index=i, actual=0x7fffffff, expected=0x80000000)]
            elif suite is casts and '-SSA' in OPTIONS[option]:
                col = suite.FORMS.index('LongInt(X - K)')
                known = [dict(index=i, actual=0, expected=ref[i])
                         for i in range(col, len(ref), len(suite.FORMS)) if ref[i] != 0]
            assert observed == known, (suite.NAME, option, observed)


def finalize(images, native, negative):
    check_native(native)
    rows = [r for s in images.values() for r in s['images'].values()]
    assert len(rows) == 28 and len({r['compiler'] for r in rows}) == 1
    assert sum(r['checks'] for r in rows) == 6508
    assert sum(r.get('returns', 0) for r in rows) == 5120
    assert sum(r.get('argumentPairs', 0) for r in rows) == 1280
    assert len(negative) == 10
    # Store the vendor input manifest once after verifying every invocation.
    inputs = native[scalar.NAME]['modes']['control']['inputsBefore']
    for info in native.values():
        for row in info['modes'].values():
            before = row.pop('inputsBefore')
            assert before == inputs
    result = dict(hardwareTested=False, model='Cortex-M4', target=TARGET.name, nativeInputs=inputs,
                  lowering=sha(ROOT/'compat/extended_narrowing.py'), images=images,
                  options=OPTIONS, native=native, diagnostics=negative)
    (WORK/'verified.json').write_bytes((json.dumps(result, indent=2)+'\n').encode('ascii'))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    finalize(check_images(), reference_run(), negative_tests())


if __name__ == '__main__':
    main()
