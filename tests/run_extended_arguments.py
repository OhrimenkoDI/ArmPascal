"""Verify H743 implicit binary64 to signed value parameters, including stack slots."""
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
import compare_targets as legacy
from run_extended_longint import BITS, TARGET, MARKER, oracle
from run_record_strings import native_values

WORK = ROOT/'build/extended-arguments'
NAME = 'ExtendedArgumentsProbe'
BIAS = 16777217
COLUMNS = ('X', 'X + 0.25', 'Tag', 'X + Bias', '2.0 * X', 'X', 'Identity(X)')


def expected_values():
    result = []
    for i, bits in enumerate(BITS):
        x, = struct.unpack('<d', struct.pack('<Q', bits))
        for value in (x, x+0.25, 100+i, x+BIAS, 2*x, x, x):
            result.append(oracle(bits, value))
    return result


def source(native):
    folder = WORK / ('native-input' if native else 'arm-input')
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / (NAME+'.mpas')
    count = len(BITS)*len(COLUMNS)
    lines = ['program '+NAME+';', f'var Results: array[0..{count}] of DWord;',
             '    XArg: Extended; IndexArg: Word;']
    if native:
        lines.append('    RawArg: ^DWord;')
    lines.extend(['function IdentityArg(IntArg: LongInt): LongInt;',
                  'begin Result := IntArg; end;',
                  'procedure StoreArgs(FirstArg, NextArg: LongInt; TagArg: Word;',
                  '                    SumArg, TwiceArg, LastArg: LongInt);', 'begin'])
    for item in ('FirstArg', 'NextArg', 'TagArg', 'SumArg', 'TwiceArg', 'LastArg'):
        lines.append(f'  Results[IndexArg] := DWord({item}); Inc(IndexArg);')
    lines.extend(['end;', 'procedure SendArgs(X: Extended; Bias: LongInt; Tag: Word);', 'begin',
                  '  StoreArgs(X, X + 0.25, Tag, X + Bias, 2.0 * X, X);',
                  '  Results[IndexArg] := DWord(IdentityArg(X)); Inc(IndexArg);',
                  'end;', 'begin', '  IndexArg := 0;'])
    for i, bits in enumerate(BITS):
        low, high = bits & 0xFFFFFFFF, bits >> 32
        if native:
            lines.extend(['  RawArg := ^DWord(@XArg);', f'  RawArg^ := \x24{low:08X};',
                          '  inc(RawArg);', f'  RawArg^ := \x24{high:08X};'])
        else:
            lines.extend([f'  System.PLongWord(@XArg)^ := \x24{low:08X};',
                          f'  System.PLongWord(System.PtrUInt(@XArg)+4)^ := \x24{high:08X};'])
        lines.append(f'  SendArgs(XArg, {BIAS}, {100+i});')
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
        assert len(values) == len(expected)
        assert hashlib.sha256((out/(NAME+'.bin')).read_bytes()).hexdigest() == meta['sha256']
        differences = [dict(index=i, actual=a, expected=b)
                       for i, (a, b) in enumerate(zip(values, expected)) if a != b]
        rows[mode] = dict(sha256=meta['sha256'], differences=differences)
        print(mode, [sum(d['index'] % len(COLUMNS) == j for d in differences)
                     for j in range(len(COLUMNS))], differences[:3], flush=True)
    return rows


def execute(out, fpu, count):
    """Sample the six actual arguments before the callee changes SP or registers."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
    from unicorn import arm_const as arm

    soft = fpu == 'soft'
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | (UC_MODE_MCLASS if soft else 0))
    cpu.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M7 if soft else arm.UC_CPU_ARM_CORTEX_A15)
    cpu.mem_map(0xe000e000, 4096)
    cpu.mem_map(TARGET.flash_base, TARGET.flash_bytes)
    cpu.mem_map(TARGET.ram_base, TARGET.ram_bytes)
    cpu.mem_write(TARGET.ram_base, b'\xa5'*TARGET.ram_bytes)
    image = (out/(NAME+'.bin')).read_bytes()
    cpu.mem_write(TARGET.flash_base, image)
    symbols = {row[2]: int(row[0], 16)
               for line in (out/(NAME+'.symbols.txt')).read_text('ascii').splitlines()
               if len(row := line.split()) == 3}
    results = symbols['U_$P$'+NAME.upper()+'_$$_RESULTS']
    symbol, = [name for name in symbols if '_$$_STOREARGS$' in name]
    entry = symbols[symbol]
    initial_sp, reset = struct.unpack_from('<II', image)
    if soft:
        cpu.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
    else:
        cpu.reg_write(arm.UC_ARM_REG_C1_C0_2, 0xf00000)
        cpu.reg_write(arm.UC_ARM_REG_FPEXC, 1 << 30)
    cpu.reg_write(arm.UC_ARM_REG_SP, initial_sp)
    calls, offsets, done = [], [], []

    def capture(uc, pc, size, user):
        sp = uc.reg_read(arm.UC_ARM_REG_SP)
        offsets.append(initial_sp-sp)
        args = [uc.reg_read(reg) for reg in (arm.UC_ARM_REG_R0, arm.UC_ARM_REG_R1,
                                             arm.UC_ARM_REG_R2, arm.UC_ARM_REG_R3)]
        args.extend(struct.unpack('<II', uc.mem_read(sp, 8)))
        calls.append(args)

    def finish(uc, access, addr, size, value, user):
        if addr == results + count*4 and size == 4 and value == MARKER:
            done.append(value)
            uc.emu_stop()

    cpu.hook_add(UC_HOOK_CODE, capture, begin=entry, end=entry)
    cpu.hook_add(UC_HOOK_MEM_WRITE, finish)
    cpu.emu_start(reset, 0, count=2000000)
    assert done == [MARKER]
    values = list(struct.unpack(f'<{count}I', cpu.mem_read(results, count*4)))
    return values, calls, offsets, symbol, initial_sp


def reject_var(profile):
    path = WORK/'arm-input/RejectLongIntVar.mpas'
    path.write_bytes(b'program RejectLongIntVar;\r\nvar X: Extended;\r\n'
                     b'procedure Touch(var Y:LongInt);\r\nbegin Y:=7;end;\r\n'
                     b'begin\r\n  Touch(X);\r\nend.\r\n')
    out = WORK/('var-'+profile)
    try:
        apc.build(path, [], out, profile, target=TARGET.name)
    except RuntimeError as error:
        diagnostic = str(error).splitlines()[0]
        assert diagnostic.startswith(str(path)+'(6,10) Error: Call by var'), diagnostic
        assert not (out/'build-result.json').exists()
        return diagnostic.replace(str(path), path.name)
    raise AssertionError('A VAR LongInt argument must not receive a converted temporary')


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    expected = expected_values()
    rows = reference(expected)
    assert all(not row['differences'] for row in rows.values()), rows
    path = source(False)
    result = dict(inputs=[f'{bits:016x}' for bits in BITS], bias=BIAS, columns=COLUMNS,
                  expected=expected, native=rows, hardwareTested=False, images={}, rejectedVar={})
    for profile in ('debug', 'release'):
        result['rejectedVar'][profile] = reject_var(profile)
        for fpu in ('auto', 'soft'):
            label = profile+'-'+fpu
            out = WORK/label
            built = apc.build(path, [], out, profile, target=TARGET.name, fpu=fpu)
            assert hashlib.sha256((out/(NAME+'.bin')).read_bytes()).hexdigest() == built['sha256']
            values, calls, offsets, symbol, initial_sp = execute(out, fpu, len(expected))
            assert values == expected, label
            assert len(calls) == len(BITS)
            for i, args in enumerate(calls):
                start = i*len(COLUMNS)
                assert args == expected[start:start+6], (label, i, args, expected[start:start+6])
            assert all((initial_sp-offset) % 4 == 0 for offset in offsets)
            code = (out/(NAME+'.disasm.txt')).read_text('ascii')
            sites = re.findall(r'^\s*([0-9a-f]+):.*\bbl\s+\w+ <'+re.escape(symbol)+'>', code, re.M)
            assert len(sites) == 1, (label, sites)
            for op in ('vadd.f64', 'vcvt.s32.f64', 'vcvt.f64.s32'):
                assert (op in code) == (fpu == 'auto'), (label, op)
            result['images'][label] = dict(sha256=built['sha256'], passed=len(values),
                checkedAtEntry=len(calls)*6, initialSP=initial_sp, offsets=sorted(set(offsets)),
                entrySPmod8=sorted({(initial_sp-offset)%8 for offset in offsets}),
                callSite=sites[0], symbol=symbol, flash=built['flashBytes'], staticRam=built['staticRamBytes'])
            print(label, len(values), 'matched, stack offsets', set(offsets), flush=True)
    (WORK/'verified.json').write_bytes((json.dumps(result, indent=2)+'\n').encode('ascii'))


if __name__ == '__main__':
    main()
