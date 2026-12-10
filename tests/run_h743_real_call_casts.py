"""Verify Real result casts and by-reference reads of typed record constants."""

import json
import struct

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_real_word_casts import unsigned_word
from run_record_strings import native_values


WORK = apc.ROOT / 'build/h743-real-call-constref'
NAME = 'RealCallReferenceProbe'
MARKER = 0x600D4303
TARGET = get_target('STM32H743VI')
INPUT = (
    0x00000000, 0x80000000, 0x3E7FFFFF, 0x3F7FFFFF, 0x3F800000, 0x3FE00000, 0xBF400000,
    0xBFE00000, 0x437EFFFF, 0x437FC000, 0x43806000, 0x477FFFFF, 0x47800000,
    0x4F7FFFFF, 0x4F800000, 0x7F800000, 0xFF800000, 0x7FC00001,
)

BODY = '''program RealCallReferenceProbe;
type TReading = record Value: DWord; end;
const First: TReading = (17);
      Offset = 1.0;
var Second: TReading;
    X: Real;
    Count: DWord;
    Results: array[0..{last}] of DWord;

function Combine(var A, B: TReading): DWord;
begin
  Result := A.Value xor B.Value;
end;

function Identity(Value: Real): Real;
begin
  Inc(Count);
  Result := Value;
end;

begin
  Second.Value := 42;
'''


def source(directory, native):
    directory.mkdir(parents=True, exist_ok=True)
    file = directory / (NAME + '.mpas')
    body = BODY.format(last=3 * len(INPUT) + 2)
    if native:
        body = body.replace('    X: Real;', '    X: Real;\n    Raw: ^DWord;')
        body += '  Raw := ^DWord(@X);\n'
    else:
        body = body.replace('Combine(var', 'Combine(constref')
    for index, bits in enumerate(INPUT):
        pointer = 'Raw^' if native else 'System.PLongWord(@X)^'
        body += f'  {pointer} := ' + '$' + format(bits, '08X') + ';\n'
        body += f'  Results[{index * 3}] := Byte(Identity(X));\n'
        body += f'  Results[{index * 3 + 1}] := Word(Identity(X));\n'
        body += f'  Results[{index * 3 + 2}] := Word(Identity(X) + Offset);\n'
    body += f'  Results[{len(INPUT) * 3}] := Combine(First, Second);\n'
    body += f'  Results[{len(INPUT) * 3 + 1}] := Count;\n'
    body += f'  Results[{len(INPUT) * 3 + 2}] := {MARKER};\n  while true do;\nend.\n'
    file.write_bytes(body.replace('\n', '\r\n').encode('ascii'))
    return file


def expected_values(toward_zero):
    results = []
    for bits in INPUT:
        value, = struct.unpack('<f', struct.pack('<I', bits))
        rounded, = struct.unpack('<f', struct.pack('<f', value + 1.0))
        if toward_zero and abs(rounded) > abs(value + 1.0):
            integer_bits, = struct.unpack('<I', struct.pack('<f', rounded))
            rounded, = struct.unpack('<f', struct.pack('<I', integer_bits - 1))
        results.extend((unsigned_word(value) & 0xFF, unsigned_word(value), unsigned_word(rounded)))
    results.extend((17 ^ 42, 3 * len(INPUT)))
    return results


def main():
    legacy.WORK = WORK / 'native'
    native = legacy.prepare_native(TARGET)
    native_out, meta = legacy.build_native(native, TARGET, source(WORK / 'native-inputs', True), [],
                                          options=('-SSA', '-O11111114'))
    nearest = expected_values(False)
    toward_zero = expected_values(True)
    values = native_values(native_out, meta, TARGET, native, NAME, len(nearest), MARKER)
    assert values == toward_zero, (values, toward_zero)

    report = {'nativeSha256': meta['sha256'], 'nativeValues': values, 'images': {}}
    adapted = source(WORK / 'arm-inputs', False)
    for profile in ('debug', 'release'):
        for mode in ('auto', 'soft', 'legacy'):
            out = WORK / (profile + '-' + mode)
            built = apc.build(adapted, [], out, profile, target=TARGET.name,
                              fpu='auto' if mode == 'legacy' else mode, legacy_fpscr=mode == 'legacy')
            values, _ = execute_target(out, NAME, len(nearest), MARKER, TARGET)
            assert values == (toward_zero if mode == 'legacy' else nearest), (profile, mode, values)
            report['images'][profile + '-' + mode] = {'sha256': built['sha256'], 'values': values}
            print(profile, mode, len(values), 'conversions and read-only references verified', flush=True)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
