"""Verify H743 binary64 function results used in signed contexts."""
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
import compare_targets as legacy
from run_extended_longint import BITS, TARGET, MARKER, oracle
from run_record_strings import native_values

WORK = ROOT/'build/extended-returns'
NAME = 'ExtendedReturnsProbe'
COLUMNS = ('result', 'assignment', 'cast', 'argument', 'calls')
EXTRA = [math.nextafter(v, d) for v in (-2.0, 2.0, -2**31, 2**31)
         for d in (-math.inf, math.inf)]
INPUTS = BITS + [struct.unpack('<Q', struct.pack('<d', x))[0] for x in EXTRA]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected_values():
    result = []
    for bits in INPUTS:
        x, = struct.unpack('<d', struct.pack('<Q', bits))
        result.extend((oracle(bits, x), oracle(bits, x+17), oracle(bits, x),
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
                  'function NarrowValue(V: Extended): LongInt;',
                  'begin Result := EchoValue(V); end;',
                  'procedure StoreValue(Arg: LongInt);',
                  'begin Results[IndexArg] := DWord(Arg); Inc(IndexArg); end;',
                  'procedure CheckValue(X: Extended; Bias: LongInt);',
                  'var Y: LongInt;', 'begin', '  Hits := 0;',
                  '  StoreValue(NarrowValue(X));',
                  '  Y := ShiftValue(X, Bias);',
                  '  StoreValue(Y);',
                  '  StoreValue(LongInt(EchoValue(X)));',
                  '  StoreValue(ShiftValue(X, Bias));',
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


def execute(out, fpu, count, name=NAME, *, shift_inputs=None, call_counts=None, events=None, target=TARGET):
    """Observe the actual return registers at the instruction following each BL."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
    from unicorn import arm_const as arm

    assert target.name in ('STM32H743VI', 'STM32F401CC', 'STM32F401RC', 'STM32F401RE')
    # FPv4-SP uses the same software Double operations in both modes.
    m4 = target.cpu == 'cortex-m4'
    soft = fpu == 'soft' or m4
    code = (out/(name+'.disasm.txt')).read_text('ascii')
    assert ('vadd.f64' in code) == (not soft)
    assert ('vcvt.s32.f64' in code) == (not soft)
    assert ('<float64_add>' in code) == soft
    assert 'vcvt.u32.f64' not in code
    sites = {}
    if call_counts is None:
        call_counts = dict(ECHOVALUE=2, SHIFTVALUE=2, NARROWVALUE=1, MIKROTRUNCEXTENDEDTOSIGNED=4)
    for symbol, number in call_counts.items():
        pattern = r'^\s*([0-9a-f]+):\s+[0-9a-f]{4} [0-9a-f]{4}\s+bl\s+\w+ <[^>]*_\$\$_'+symbol+r'\$'
        calls = re.findall(pattern, code, re.M)
        assert len(calls) == number, (symbol, calls)
        sites.update({int(pc, 16)+4: symbol for pc in calls})
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | (UC_MODE_MCLASS if soft else 0))
    core = arm.UC_CPU_ARM_CORTEX_M4 if m4 else arm.UC_CPU_ARM_CORTEX_M7
    cpu.ctl_set_cpu_model(core if soft else arm.UC_CPU_ARM_CORTEX_A15)
    cpu.mem_map(0xe000e000, 4096)
    cpu.mem_map(target.flash_base, target.flash_bytes)
    cpu.mem_map(target.ram_base, target.ram_bytes)
    cpu.mem_write(target.ram_base, b'\xa5'*target.ram_bytes)
    image = (out/(name+'.bin')).read_bytes()
    cpu.mem_write(target.flash_base, image)
    symbols = {row[2]: int(row[0], 16)
               for line in (out/(name+'.symbols.txt')).read_text('ascii').splitlines()
               if len(row := line.split()) == 3}
    results = symbols['U_$P$'+name.upper()+'_$$_RESULTS']
    initial_sp, reset = struct.unpack_from('<II', image)
    if soft:
        cpu.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
    else:
        cpu.reg_write(arm.UC_ARM_REG_C1_C0_2, 0xf00000)
        cpu.reg_write(arm.UC_ARM_REG_FPEXC, 1 << 30)
    cpu.reg_write(arm.UC_ARM_REG_SP, initial_sp)
    returns = {symbol: [] for symbol in sites.values()}
    done = []

    def capture(uc, pc, size, user):
        name = sites[pc]
        value = uc.reg_read(arm.UC_ARM_REG_R0)
        if name in ('ECHOVALUE', 'SHIFTVALUE'):
            value |= uc.reg_read(arm.UC_ARM_REG_R1) << 32
        returns[name].append(value)
        if events is not None:
            events.append(name)

    def finish(uc, access, addr, size, value, user):
        if addr == results + count*4 and size == 4 and value == MARKER:
            done.append(value)
            uc.emu_stop()

    for address in sites:
        cpu.hook_add(UC_HOOK_CODE, capture, begin=address, end=address)
    if shift_inputs is not None:
        entry, = [pc for key, pc in symbols.items() if '_$$_SHIFTVALUE$' in key]

        def capture_input(uc, pc, size, user):
            value = uc.reg_read(arm.UC_ARM_REG_R0) | uc.reg_read(arm.UC_ARM_REG_R1) << 32
            shift_inputs.append((value, uc.reg_read(arm.UC_ARM_REG_R2)))

        cpu.hook_add(UC_HOOK_CODE, capture_input, begin=entry, end=entry)
    cpu.hook_add(UC_HOOK_MEM_WRITE, finish)
    cpu.emu_start(reset, 0, count=2000000)
    assert done == [MARKER]
    values = list(struct.unpack(f'<{count}I', cpu.mem_read(results, count*4)))
    return values, sites, returns


def reject_reference(profile):
    path = WORK/'arm-input/RejectReference.mpas'
    path.write_bytes(b'program RejectReference;\r\nvar X:Extended;\r\n'
                     b'function Echo(V:Extended):Extended;\r\nbegin Result:=V;end;\r\n'
                     b'procedure Keep(var Y:LongInt);\r\nbegin Y:=7;end;\r\n'
                     b'begin\r\n  Keep(Echo(X));\r\nend.\r\n')
    out = WORK/('reference-'+profile)
    try:
        apc.build(path, [], out, profile, target=TARGET.name)
    except RuntimeError as error:
        diagnostic = str(error).splitlines()[0]
        assert diagnostic.startswith(str(path)+'(8,15) Error: Call by var'), diagnostic
        assert not (out/'build-result.json').exists()
        return diagnostic.replace(str(path), path.name)
    raise AssertionError('Function results cannot be passed as VAR LongInt')


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    expected = expected_values()
    rows = reference(expected)
    assert all(not row['differences'] for row in rows.values()), rows
    path = source(False)
    result = dict(inputs=[f'{bits:016x}' for bits in INPUTS], columns=COLUMNS, expected=expected,
                  native=rows, hardwareTested=False, images={}, armSource=sha(path), rejectedReference={},
                  nativeSource=sha(source(True)), narrowing=sha(ROOT/'compat/extended_narrowing.py'))
    shifted = []
    for bits in INPUTS:
        x, = struct.unpack('<d', struct.pack('<Q', bits))
        shifted.append(struct.unpack('<Q', struct.pack('<d', x+17))[0])
    registers = dict(ECHOVALUE=[x for x in INPUTS for _ in range(2)],
                     SHIFTVALUE=[x for x in shifted for _ in range(2)],
                     NARROWVALUE=expected[::5],
                     MIKROTRUNCEXTENDEDTOSIGNED=[x for i, x in enumerate(expected) if i % 5 != 4])
    for profile in ('debug', 'release'):
        result['rejectedReference'][profile] = reject_reference(profile)
        for fpu in ('auto', 'soft'):
            label = profile+'-'+fpu
            out = WORK/label
            built = apc.build(path, [], out, profile, target=TARGET.name, fpu=fpu)
            assert sha(out/(NAME+'.bin')) == built['sha256']
            values, sites, actual = execute(out, fpu, len(expected))
            assert values == expected, label
            for symbol, wanted in registers.items():
                samples = actual[symbol]
                assert len(samples) == len(wanted), (label, symbol, len(samples))
                assert samples == wanted, (label, symbol, [(i, hex(x), hex(y))
                    for i, (x, y) in enumerate(zip(samples, wanted)) if x != y][:5])
            result['images'][label] = dict(sha256=built['sha256'], passed=len(values),
                model='Cortex-M7' if fpu == 'soft' else 'Cortex-A15 Thumb',
                compiler=built['compilerSha256'], fingerprint=built['rtlFingerprint'],
                returnSites={hex(pc): symbol for pc, symbol in sites.items()},
                checkedReturns={name: len(samples) for name, samples in actual.items()},
                flash=built['flashBytes'], staticRam=built['staticRamBytes'])
            print(label, len(values), 'matched, verified return registers', flush=True)
    (WORK/'verified.json').write_bytes((json.dumps(result, indent=2)+'\n').encode('ascii'))


if __name__ == '__main__':
    main()
