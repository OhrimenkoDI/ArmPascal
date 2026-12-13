"""Check promotion both inside and around H743 Extended calls."""
import json
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
import compare_targets as legacy
from run_extended_longint import TARGET, MARKER, oracle
from run_extended_returns import INPUTS, execute, sha
from run_record_strings import native_values

WORK = ROOT/'build/extended-call-math'
NAME = 'ExtendedCallMath'
COLUMNS = ('result', 'assignment', 'cast', 'argument', 'calls')


def expected_values():
    result = []
    for bits in INPUTS:
        x, = struct.unpack('<d', struct.pack('<Q', bits))
        result.extend((oracle(bits, x*x+17), oracle(bits, x+17), oracle(bits, ((x+0.25)+17)-17),
                       oracle(bits, x+17), 4))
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
                  'begin Inc(Hits); Result := V; end;',
                  'function ShiftValue(V: Extended; K: LongInt): Extended;',
                  'begin Inc(Hits); Result := V + K; end;',
                  'function NarrowValue(V: Extended; K: LongInt): LongInt;',
                  'begin Result := ShiftValue(V * V, K); end;',
                  'procedure StoreValue(Arg: LongInt);',
                  'begin Results[IndexArg] := DWord(Arg); Inc(IndexArg); end;',
                  'procedure CheckValue(X: Extended; Bias: LongInt);',
                  'var Y: LongInt;', 'begin', '  Hits := 0;',
                  '  StoreValue(NarrowValue(X, Bias));',
                  '  Y := EchoValue(X) + Bias;',
                  '  StoreValue(Y);',
                  '  StoreValue(LongInt(ShiftValue(X + 0.25, Bias) - Bias));',
                  '  StoreValue(EchoValue(X + Bias));',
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


def trace_native(out, compiler, observed):
    """Sample both operands and the results of multiplication and addition."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn import arm_const as arm
    config = legacy.machine(TARGET, compiler)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base, size in config['regions']:
        cpu.mem_map(base, size)
    for base, size in config['ramRegions']:
        cpu.mem_write(base, b'\xa5'*size)
    data = (out/(NAME+'.bin')).read_bytes()
    cpu.mem_write(config['flashBase'], data)
    sp, reset = struct.unpack_from('<II', data)
    cpu.reg_write(arm.UC_ARM_REG_SP, sp)
    cpu.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
    listing = (out/(NAME+'.lst')).read_text('latin1')
    body = listing.split('_NarrowValue:', 1)[1].split('L_end_NarrowValue:', 1)[0]
    def site(name):
        address, = re.findall(r'^(0x\w+)\s+0x\w+\s+BL\s+'+name+r'\+0', body, re.M)
        return int(address, 16)

    multiply = site('__Mul_DP')
    convert = site('__LongDoubleToSignedIntegral')
    rows = []
    def sample(uc, pc, size, user):
        lo, hi = uc.reg_read(arm.UC_ARM_REG_R0), uc.reg_read(arm.UC_ARM_REG_R1)
        value = lo | hi << 32
        if pc == multiply:
            other = uc.reg_read(arm.UC_ARM_REG_R2) | uc.reg_read(arm.UC_ARM_REG_R3) << 32
            assert value == other == INPUTS[len(rows)]
            rows.append({'input': f'{value:016x}'})
        elif pc == multiply+4:
            rows[-1]['product'] = f'{value:016x}'
        elif pc == convert:
            rows[-1]['sum'] = f'{value:016x}'
        else:
            assert lo == observed[5*(len(rows)-1)]
            rows[-1]['integer'] = f'{lo:08x}'
            if len(rows) == len(INPUTS):
                uc.emu_stop()

    for address in (multiply, multiply+4, convert, convert+4):
        cpu.hook_add(UC_HOOK_CODE, sample, begin=address, end=address)
    cpu.emu_start(reset, 0, count=2000000)
    assert len(rows) == len(INPUTS) and all(len(row) == 4 for row in rows)
    return rows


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
                          trace=trace_native(out, compiler, values),
                          compilerSha256=sha(compiler/'mPARM.exe'))
        print(mode, len(differences), differences[:3], flush=True)
    return rows


def as_bits(value):
    return struct.unpack('<Q', struct.pack('<d', value))[0]


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    expected = expected_values()
    rows = reference(expected)
    # SD35 records a difference in the original compiler, not a desired conversion.
    neg_nan = INPUTS.index(0xfff8000000000042)
    for row in rows.values():
        assert row['differences'] == [dict(index=5*neg_nan, actual=0x7fffffff, expected=0x80000000)]
        for i in (INPUTS.index(0x7ff8000000000042), neg_nan):
            assert row['trace'][i]['product'] == row['trace'][i]['sum'] == '7ff0000000000000'
    path = source(False)
    report = dict(inputs=[f'{bits:016x}' for bits in INPUTS], columns=COLUMNS, expected=expected,
                  native=rows, hardwareTested=False, images={}, armSource=sha(path),
                  nativeSource=sha(source(True)), narrowing=sha(ROOT/'compat/extended_narrowing.py'))
    echo, shift, parameters = [], [], []
    for bits in INPUTS:
        x, = struct.unpack('<d', struct.pack('<Q', bits))
        echo.extend((bits, as_bits(x+17)))
        shift.extend((as_bits(x*x+17), as_bits((x+0.25)+17)))
        parameters.extend(((as_bits(x*x), 17), (as_bits(x+0.25), 17)))
    registers = dict(ECHOVALUE=echo, SHIFTVALUE=shift, NARROWVALUE=expected[::5],
                     MIKROTRUNCEXTENDEDTOSIGNED=[x for i, x in enumerate(expected) if i % 5 != 4])
    for profile in ('debug', 'release'):
        for fpu in ('auto', 'soft'):
            label = profile+'-'+fpu
            out = WORK/label
            built = apc.build(path, [], out, profile, target=TARGET.name, fpu=fpu)
            assert sha(out/(NAME+'.bin')) == built['sha256']
            code = (out/(NAME+'.disasm.txt')).read_text('ascii')
            for op in ('vmul.f64', 'vsub.f64'):
                assert (op in code) == (fpu == 'auto')
            for op in ('float64_mul', 'float64_sub'):
                assert bool(re.search(r'\bbl\s+\w+ <'+op+'>', code)) == (fpu == 'soft')
            observed = []
            values, sites, actual = execute(out, fpu, len(expected), NAME, shift_inputs=observed)
            assert values == expected, label
            assert observed == parameters, (label, [(i, a, b) for i, (a, b) in
                enumerate(zip(observed, parameters, strict=True)) if a != b][:5])
            assert actual == registers, (label, [key for key in registers if actual[key] != registers[key]])
            trace = [dict(input=f'{bits:016x}', product=f'{observed[i*2][0]:016x}',
                          sum=f'{actual["SHIFTVALUE"][i*2]:016x}', integer=f'{values[i*5]:08x}')
                     for i, bits in enumerate(INPUTS)]
            if 'trace' in report:
                assert trace == report['trace']
            else:
                report['trace'] = trace
            report['images'][label] = dict(sha256=built['sha256'], passed=len(values),
                model='Cortex-M7' if fpu == 'soft' else 'Cortex-A15 Thumb',
                compiler=built['compilerSha256'], fingerprint=built['rtlFingerprint'],
                returnSites={hex(pc): symbol for pc, symbol in sites.items()},
                checkedReturns={name: len(samples) for name, samples in actual.items()},
                checkedArgumentPairs=len(observed), flash=built['flashBytes'], staticRam=built['staticRamBytes'])
            print(label, len(values), 'matched, verified inputs and returns', flush=True)
    for row in rows.values():
        for i, (native, arm) in enumerate(zip(row['trace'], report['trace'], strict=True)):
            if INPUTS[i] not in (0x7ff8000000000042, 0xfff8000000000042):
                assert arm == native, (i, native, arm)
    (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode('ascii'))


if __name__ == '__main__':
    main()
