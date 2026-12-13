"""Check nested Extended calls, argument evaluation and the order of effects on H743."""
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
import compare_targets as legacy
from run_extended_longint import TARGET, MARKER, oracle
from run_extended_returns import INPUTS, execute, sha
from run_record_strings import native_values

WORK = ROOT/'build/extended-chain'
NAME = 'CallChain'
COLUMNS = ('result', 'assignment', 'cast', 'argument', 'ternaryTrace')


# Append one ternary digit per evaluation. E = EchoValue (1), S = ShiftValue (2).
ORDER = 'ES' + 'EE' + 'SES' + 'SE'
TRACE = int(ORDER.replace('E', '1').replace('S', '2'), 3)


def expected_values():
    result = []
    for bits in INPUTS:
        x, = struct.unpack('<d', struct.pack('<Q', bits))
        result.extend((oracle(bits, x+17), oracle(bits, x+0.25),
                       oracle(bits, (x+17)+17), oracle(bits, x+17), TRACE))
    return result


def source(native):
    folder = WORK / ('native-input' if native else 'arm-input')
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / (NAME+'.mpas')
    count = len(INPUTS)*len(COLUMNS)
    lines = ['program '+NAME+';', f'var Results: array[0..{count}] of DWord;',
             '    XArg: Extended; IndexArg, Hits: Word;']
    if native:
        lines.append('    RawArg: ^DWord;')
    lines.extend(['function EchoValue(V: Extended): Extended;',
                  'begin Hits := Hits * 3 + 1; Result := V; end;',
                  'function ShiftValue(V: Extended; K: LongInt): Extended;',
                  'begin Hits := Hits * 3 + 2; Result := V + K; end;',
                  'function NarrowValue(V: Extended; K: LongInt): LongInt;',
                  'begin Result := ShiftValue(EchoValue(V), K); end;',
                  'procedure StoreValue(Arg: LongInt);',
                  'begin Results[IndexArg] := DWord(Arg); Inc(IndexArg); end;',
                  'procedure CheckValue(X: Extended; Bias: LongInt);',
                  'var Y: LongInt;', 'begin', '  Hits := 0;',
                  '  StoreValue(NarrowValue(X, Bias));',
                  '  Y := EchoValue(EchoValue(X + 0.25));',
                  '  StoreValue(Y);',
                  '  StoreValue(LongInt(ShiftValue(EchoValue(ShiftValue(X, Bias)), Bias)));',
                  '  StoreValue(EchoValue(ShiftValue(X, Bias)));',
                  '  Results[IndexArg] := Hits; Inc(IndexArg);',
                  'end;', 'begin', '  IndexArg := 0;'])
    for bits in INPUTS:
        low, high = bits & 0xFFFFFFFF, bits >> 32
        if native:
            lines.extend(['  RawArg := ^DWord(@XArg);', f'  RawArg^ := \x24{low:08X};',
                          '  inc(RawArg);', f'  RawArg^ := \x24{high:08X};'])
        else:
            lines.extend([f'  System.PLongWord(@XArg)^ := \x24{low:08X};',
                          f'  System.PLongWord(System.PtrUInt(@XArg)+4)^ := \x24{high:08X};'])
        lines.append('  CheckValue(XArg, 17);')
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
        assert len(values) == len(expected) and sha(out/(NAME+'.bin')) == meta['sha256']
        differences = [dict(index=i, actual=a, expected=b)
                       for i, (a, b) in enumerate(zip(values, expected)) if a != b]
        rows[mode] = dict(sha256=meta['sha256'], differences=differences,
                          compilerSha256=sha(compiler/'mPARM.exe'))
        print(mode, len(differences), differences[:3], flush=True)
    return rows


def as_bits(value):
    return struct.unpack('<Q', struct.pack('<d', value))[0]


def check_sequence():
    echo, shift, parameters = [], [], []
    for bits in INPUTS:
        x, = struct.unpack('<d', struct.pack('<Q', bits))
        first = as_bits(x+17)
        quarter = as_bits(x+0.25)
        echo.extend((bits, quarter, quarter, first, first))
        shift.extend((first, first, as_bits((x+17)+17), first))
        parameters.extend(((bits, 17), (bits, 17), (first, 17), (bits, 17)))
    expected = expected_values()
    registers = dict(ECHOVALUE=echo, SHIFTVALUE=shift, NARROWVALUE=expected[::5],
                     MIKROTRUNCEXTENDEDTOSIGNED=[x for i, x in enumerate(expected) if i % 5 != 4])
    labels = dict(E='ECHOVALUE', S='SHIFTVALUE', T='MIKROTRUNCEXTENDEDTOSIGNED', N='NARROWVALUE')
    # T is only valid after the final Extended result, N returns the first signed result.
    pattern = 'ESTN' + 'EET' + 'SEST' + 'SET'
    assert ''.join(c for c in pattern if c in 'ES') == ORDER
    order = [labels[c] for c in pattern]
    counts = {name: order.count(name) for name in registers}
    path = source(False)
    result = dict(armSource=sha(path), narrowing=sha(ROOT/'compat/extended_narrowing.py'),
                  inputs=[f'{bits:016x}' for bits in INPUTS], expected=expected, columns=COLUMNS,
                  returnOrder=order, trace=TRACE, hardwareTested=False, images={})
    for profile in ('debug', 'release'):
        for fpu in ('auto', 'soft'):
            label = profile+'-'+fpu
            out = WORK/label
            built = apc.build(path, [], out, profile, target=TARGET.name, fpu=fpu)
            assert sha(out/(NAME+'.bin')) == built['sha256']
            events, args = [], []
            values, sites, actual = execute(out, fpu, len(expected), NAME, shift_inputs=args,
                                           call_counts=counts, events=events)
            assert values == expected, (label, [(i,a,b) for i,(a,b) in
                enumerate(zip(values, expected, strict=True)) if a != b][:5])
            assert events == order*len(INPUTS), (label, events[:len(order)])
            assert args == parameters, (label, [(i,a,b) for i,(a,b) in
                enumerate(zip(args, parameters, strict=True)) if a != b][:5])
            assert actual == registers, (label, [key for key in registers if actual[key] != registers[key]])
            result['images'][label] = dict(sha256=built['sha256'], passed=len(values),
                model='Cortex-M7' if fpu == 'soft' else 'Cortex-A15 Thumb',
                compiler=built['compilerSha256'], fingerprint=built['rtlFingerprint'],
                returnSites={hex(pc): symbol for pc, symbol in sites.items()},
                checkedReturns={name: len(samples) for name, samples in actual.items()},
                checkedOrder=len(events), checkedArgumentPairs=len(args),
                flash=built['flashBytes'], staticRam=built['staticRamBytes'])
            print(label, len(values), 'matched and', len(events), 'returns verified in order', flush=True)
    return result


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    result = check_sequence()
    result['native'] = reference(result['expected'])
    assert all(not row['differences'] for row in result['native'].values())
    result['nativeSource'] = sha(source(True))
    (WORK/'verified.json').write_bytes((json.dumps(result, indent=2)+'\n').encode('ascii'))


if __name__ == '__main__':
    main()
