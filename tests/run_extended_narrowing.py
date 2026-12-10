"""Verify H743 implicit narrowing against a binary64 oracle and mPARM."""
import json
import math
import struct

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/h743-extended-narrowing'
NAME = 'ExtendedNarrowingProbe'
TARGET = get_target('STM32H743VI')
MARKER = 0x600D0026
BITS = [struct.unpack('<Q', struct.pack('<d', value))[0] for value in (
    -2**31 - 1, -2**31, -257.75, -129.875, -1.75, -0.75, -0.0, 0.0, 1e-310, 0.75, 1.75,
    127.75, 254.999, 255.75, 256.75, 65535.75, 65536.75, 9499.75, 2**32 - 0.5, 2**32 + 0.5,
    math.inf, -math.inf,
)] + [0x7FF8000000000042, 0xFFF8000000000042]


def oracle(bits, value, mask):
    negative = bool(bits >> 63)
    if math.isnan(value):
        return 0 if negative else mask
    if negative and value <= -2**31:
        return 0
    if not negative and value >= 2**32:
        return mask
    return math.trunc(value) & mask


def source(directory, native):
    directory.mkdir(parents=True, exist_ok=True)
    name = directory / (NAME + '.mpas')
    code = [f'program {NAME};',
            f'var Results: array[0..{len(BITS)*3}] of DWord;',
            '    X: Extended;']
    if native:
        code.append('    Raw: ^DWord;')
    code += ['function NarrowByte(Value: Extended): Byte;',
             'begin Result := Value; end;',
             'function NarrowWord(Value: Extended): Word;',
             'begin Result := Value; end;',
             'function ScaledWord(Value: Extended): Word;',
             'var IntegerPart: Word;',
             'begin IntegerPart := Value / 100.0; Result := IntegerPart; end;',
             'begin']
    for index, bits in enumerate(BITS):
        low, high = format(bits & 0xFFFFFFFF, '08X'), format(bits >> 32, '08X')
        if native:
            code.extend(('  Raw := ^DWord(@X);', '  Raw^ := $' + low + ';',
                         '  inc(Raw);', '  Raw^ := $' + high + ';'))
        else:
            code.extend(('  System.PLongWord(@X)^ := $' + low + ';',
                         '  System.PLongWord(System.PtrUInt(@X) + 4)^ := $' + high + ';'))
        code.extend((f'  Results[{index * 3}] := NarrowByte(X);',
                     f'  Results[{index * 3 + 1}] := NarrowWord(X);',
                     f'  Results[{index * 3 + 2}] := ScaledWord(X);'))
    code.extend((f'  Results[{len(BITS) * 3}] := {MARKER};', '  while true do;', 'end.', ''))
    name.write_bytes('\r\n'.join(code).encode('ascii'))
    return name


def main():
    wanted = []
    for bits in BITS:
        value, = struct.unpack('<d', struct.pack('<Q', bits))
        wanted.extend((oracle(bits, value, 0xFF), oracle(bits, value, 0xFFFF),
                       oracle(bits, value / 100.0, 0xFFFF)))

    legacy.WORK = WORK / 'native'
    native = legacy.prepare_native(TARGET)
    native_out, meta = legacy.build_native(native, TARGET, source(WORK / 'native-inputs', True), [],
                                          options=('-SSA', '-O11111114'))
    native_results = native_values(native_out, meta, TARGET, native, NAME, len(wanted), MARKER)
    assert native_results == wanted, list(zip(native_results, wanted))

    results = {'nativeSha256': meta['sha256'], 'expected': wanted, 'images': {}}
    adapted = source(WORK / 'arm-inputs', False)
    for profile in ('debug', 'release'):
        for fpu in ('auto', 'soft'):
            out = WORK / (profile + '-' + fpu)
            built = apc.build(adapted, [], out, profile, target=TARGET.name, fpu=fpu)
            values = None
            if fpu == 'soft':
                values, _ = execute_target(out, NAME, len(wanted), MARKER, TARGET)
                assert values == wanted, (profile, fpu, list(zip(values, wanted)))
            code = (out / (NAME + '.disasm.txt')).read_text(encoding='ascii').casefold()
            for instruction in ('vcvt.u32.f64', 'vcvt.s32.f64'):
                assert (instruction in code) == (fpu == 'auto'), (profile, fpu, instruction)
            results['images'][profile + '-' + fpu] = {'sha256': built['sha256'], 'values': values}
            print(profile, fpu, 'binary64 conversion instructions verified' if values is None
                  else f'{len(values)} binary64 narrowing results matched')
    (WORK / 'results.json').write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
