"""Check H743 signed binary64 conversion with a neutral native and FPC probe."""
import json
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests'), str(ROOT/'tmp/testdeps')]
import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values

MIXED = __name__ == '__main__' and sys.argv[1:] == ['--mixed']
WORK = ROOT/('build/extended-mixed' if MIXED else 'build/extended-longint')
TARGET = get_target('STM32H743VI')
NAME = 'MixedExtendedProbe' if MIXED else 'SignedExtendedProbe'
MARKER = 0x600D5132
BITS = [struct.unpack('<Q', struct.pack('<d', x))[0] for x in (
    -2**40, -2**32, -2**31-1, -2**31-0.5, -2**31, -2**31+0.25,
    -16777217.75, -129.875, -2.5, -1.99, -0.75, -1e-310, -0.0, 0.0,
    1e-310, 0.75, 1.99, 2.5, 127.75, 65535.75, 16777217.75,
    2**31-1, 2**31-0.25, 2**31, 2**31+1, 2**32-1, 2**32, 2**40,
    math.inf, -math.inf,
)] + [0x7ff8000000000042, 0xfff8000000000042]


def source(native):
    folder = WORK/('native-input' if native else 'arm-input')
    folder.mkdir(parents=True, exist_ok=True)
    file = folder/(NAME+'.mpas')
    code = ['program '+NAME+';', f'var Results: array[0..{len(BITS)*3}] of DWord;',
            '    X: Extended; Y: LongInt;']
    if native:
        code.append('    Raw: ^DWord;')
    if MIXED:
        code.extend(['function Narrow(V: Extended; Bias: LongInt): LongInt;',
                     'begin Result := V - Bias; end;',
                     'function Scaled(V: Extended; Factor: LongInt): LongInt;',
                     'var Temp: LongInt;',
                     'begin Temp := Factor * V; Result := Temp; end;',
                     'begin'])
    else:
        code.extend(['function Narrow(V: Extended): LongInt;',
                     'begin Result := V; end;',
                     'function Scaled(V: Extended): LongInt;',
                     'var Temp: LongInt;',
                     'begin Temp := V / 2.0; Result := Temp; end;',
                     'begin'])
    for i, bits in enumerate(BITS):
        lo, hi = f'\x24{bits & 0xFFFFFFFF:08X}', f'\x24{bits >> 32:08X}'
        if native:
            code.extend(['  Raw := ^DWord(@X);', f'  Raw^ := {lo};',
                         '  inc(Raw);', f'  Raw^ := {hi};'])
        else:
            code.extend([f'  System.PLongWord(@X)^ := {lo};',
                         f'  System.PLongWord(System.PtrUInt(@X)+4)^ := {hi};'])
        cast, narrow, scaled = (('LongInt(X)', 'X, 17', 'X, -3') if MIXED else ('X', 'X', 'X'))
        code.extend([f'  Y := {cast};', f'  Results[{i*3}] := DWord(Y);',
                     f'  Results[{i*3+1}] := DWord(Narrow({narrow}));',
                     f'  Results[{i*3+2}] := DWord(Scaled({scaled}));'])
    code.extend([f'  Results[{len(BITS)*3}] := {MARKER};', '  while true do;', 'end.', ''])
    file.write_bytes('\r\n'.join(code).encode('ascii'))
    return file


def reference(options=('-SSA', '-O11111114'), folder='native'):
    legacy.WORK = WORK / folder
    native = legacy.prepare_native(TARGET)
    out, meta = legacy.build_native(native, TARGET, source(True), [], options=options)
    return native_values(out, meta, TARGET, native, NAME, len(BITS)*3, MARKER), meta['sha256']


def run_vfp(out, name=NAME, count=len(BITS)*3, *, watch_symbols=()):
    """Run the linked Thumb image on a model with double-precision VFP."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_MEM_WRITE
    from unicorn.arm_const import (UC_CPU_ARM_CORTEX_A15, UC_ARM_REG_C1_C0_2,
                                   UC_ARM_REG_FPEXC, UC_ARM_REG_SP)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A15)
    cpu.mem_map(0xe000e000, 4096)  # CPACR accessed by SysInitFPU
    cpu.mem_map(TARGET.flash_base, TARGET.flash_bytes)
    cpu.mem_map(TARGET.ram_base, TARGET.ram_bytes)
    binary = (out/(name+'.bin')).read_bytes()
    cpu.mem_write(TARGET.flash_base, binary)
    symbols = {row[2]: int(row[0], 16)
               for line in (out/(name+'.symbols.txt')).read_text('ascii').splitlines()
               if len(row := line.split()) == 3}
    results = symbols['U_$P$'+name.upper()+'_$$_RESULTS']
    cpu.reg_write(UC_ARM_REG_C1_C0_2, 0xf00000)
    cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    sp = struct.unpack_from('<I', binary)[0]
    cpu.reg_write(UC_ARM_REG_SP, sp)
    if watch_symbols:
        from unicorn import UC_HOOK_CODE
        watched = {address: symbol for symbol, address in symbols.items()
                   if any(part in symbol for part in watch_symbols)}
        calls = dict.fromkeys(watched.values(), 0)
        minimum_sp = sp

        def sample(uc, pc, size, user):
            nonlocal minimum_sp
            minimum_sp = min(minimum_sp, uc.reg_read(UC_ARM_REG_SP))
            if pc in watched:
                calls[watched[pc]] += 1

        cpu.hook_add(UC_HOOK_CODE, sample)

    done = []
    def stop(uc, access, addr, size, value, user):
        if addr == results + count*4 and size == 4 and value == MARKER:
            done.append(value)
            uc.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_WRITE, stop)
    cpu.emu_start(struct.unpack_from('<I', binary, 4)[0], 0, count=1000000)
    assert done == [MARKER]
    values = list(struct.unpack(f'<{count}I', cpu.mem_read(results, count*4)))
    if watch_symbols:
        return values, dict(watchedCalls=calls, observedStackBytes=sp-minimum_sp)
    return values


def oracle(bits, value):
    if math.isnan(value):
        return 0x80000000 if bits >> 63 else 0x7fffffff
    if value >= 2**31:
        return 0x7fffffff
    if value <= -2**31:
        return 0x80000000
    return math.trunc(value) & 0xffffffff


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    expected = []
    for bits in BITS:
        x, = struct.unpack('<d', struct.pack('<Q', bits))
        values = (x, x-17, -3*x) if MIXED else (x, x, x/2)
        expected.extend(oracle(bits, y) for y in values)
    original, digest = reference()
    if not MIXED:
        assert original == expected, list(zip(original, expected))
    result = dict(nativeSha256=digest, inputs=[f'{n:016x}' for n in BITS],
                  expected=expected, images={})
    if MIXED:
        result['nativeModes'] = {}
        for folder, options in [('native', ('-SSA', '-O11111114')), ('ssa', ('-SSA',)),
                                ('opt', ('-O11111114',)), ('control', ())]:
            values, sha = (original, digest) if folder == 'native' else reference(options, folder)
            assert len(values) == len(expected)
            assert values[::3] == expected[::3]
            # NaN sign propagation during multiplication differs between runtimes.
            assert values[2:-6:3] == expected[2:-6:3]
            if '-SSA' not in options:
                assert values[1::3] == expected[1::3]
            differences = [dict(index=i, actual=a, expected=b)
                           for i, (a, b) in enumerate(zip(values, expected)) if a != b]
            result['nativeModes'][folder] = dict(options=options, sha256=sha, differences=differences)
            print(folder, len(differences), 'native deviations', flush=True)
    path = source(False)
    for profile in ('debug', 'release'):
        for fpu in ('auto', 'soft'):
            out = WORK/(profile+'-'+fpu)
            built = apc.build(path, [], out, profile, target=TARGET.name, fpu=fpu)
            code = (out/(NAME+'.disasm.txt')).read_text('ascii').lower()
            assert ('vcvt.s32.f64' in code) == (fpu == 'auto')
            assert 'vcvt.u32.f64' not in code
            if MIXED and fpu == 'auto':
                assert 'vsub.f64' in code and 'vmul.f64' in code
            if fpu == 'soft':
                actual, _ = execute_target(out, NAME, len(expected), MARKER, TARGET)
            else:
                actual = run_vfp(out)
            assert actual == expected, (profile, fpu, [(i,a,b) for i,(a,b) in enumerate(zip(actual,expected)) if a!=b])
            result['images'][profile+'-'+fpu] = dict(sha256=built['sha256'], passed=len(actual))
            print(profile, fpu, len(actual), 'matched', flush=True)
    (WORK/'verified.json').write_text(json.dumps(result, indent=2)+'\n', encoding='ascii')


if __name__ == '__main__':
    if sys.argv[1:] and not MIXED:
        raise SystemExit('usage: run_extended_longint.py [--mixed]')
    main()
