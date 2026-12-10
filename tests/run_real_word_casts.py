"""Compare mPARM and ARM Pascal for finite and exceptional binary32 Word casts."""

import json
import math
import struct

import apc
import compare_targets as legacy
from arm_emulator import execute_target
from compat.targets import get_target
from run_record_strings import native_values


WORK = apc.ROOT / 'build/real-word-casts'
NAME = 'RealWordCastProbe'
MARKER = 0x600D00A1
# Covers signed zero, subnormals, integer boundaries, the unsigned limit and NaNs.
INPUT = (
    0x00000000, 0x80000000, 0x00000001, 0x807FFFFF, 0x3E7FFFFF, 0x3EFAE148, 0x3F000000,
    0x3F7FFFFF, 0x3F800000, 0x3FC00000, 0x40200000, 0xBF400000, 0xBFE00000,
    0x477FFEFF, 0x477FFFFF, 0x47800000, 0x47800080, 0x4F7FFFFF, 0x4F800000,
    0x7F800000, 0xFF800000, 0x7FA00001, 0x7FC00001, 0xFFC00001,
)
BODY = '''program RealWordCastProbe;
type TReading = record Value: Real; end;
     TPacket = record Reading: TReading; end;
var Results: array[0..{last}] of DWord;
    X: Real;
    Packet: TPacket;
    Raw: ^DWord;
function Convert(Value: Real): Word;
begin
  Result := Word(Value);
end;
function Affine(Value: Real): Word;
begin
  Result := Word((Value * 2.0) + 0.5);
end;
function RecordAffine(Value: Real): Word;
begin
  Packet.Reading.Value := Value;
  Result := Word((Packet.Reading.Value * 2.0) + 0.5);
end;
begin
'''


def unsigned_word(value):
    if math.isnan(value) or value <= 0.0:
        return 0
    if value >= 4294967296.0:
        return 65535
    return int(value) & 0xFFFF


def main():
    source = WORK / 'inputs' / (NAME + '.mpas')
    source.parent.mkdir(parents=True, exist_ok=True)
    operations = [(bits, conversion) for bits in INPUT for conversion in ('Convert', 'Affine', 'RecordAffine')
                  if conversion == 'Convert' or (bits & 0x7FFFFFFF) < 0x7F800000]
    count = len(operations)
    body = BODY.format(last=count) + '  Raw := ^DWord(@X);\n' + ''.join(
        f'  Raw^ := ${bits:08X}; Results[{i}] := {conversion}(X);\n'
        for i, (bits, conversion) in enumerate(operations)
    )
    body += f'  Results[{count}] := ${MARKER:08X};\n  while true do;\nend.\n'
    source.write_bytes(body.replace('\n', '\r\n').encode('ascii'))
    native_target = get_target('STM32H743VI')
    legacy.WORK = WORK / 'native'
    compiler = legacy.prepare_native(native_target)
    native_out, native = legacy.build_native(compiler, native_target, source, [], options=('-SSA', '-O11111114'))
    native_results = native_values(native_out, native, native_target, compiler, NAME, count, MARKER)
    expected = []
    legacy_expected = []
    for bits, conversion in operations:
        value, = struct.unpack('<f', struct.pack('<I', bits))
        exact = value
        if conversion in ('Affine', 'RecordAffine'):
            exact = value * 2 + 0.5
            value, = struct.unpack('<f', struct.pack('<f', exact))
        expected.append(unsigned_word(value))
        if conversion in ('Affine', 'RecordAffine') and abs(value) > abs(exact):
            magnitude_step, = struct.unpack('<I', struct.pack('<f', value))
            value, = struct.unpack('<f', struct.pack('<I', magnitude_step - 1))
        legacy_expected.append(unsigned_word(value))
    assert native_results == legacy_expected, (native_results, legacy_expected)
    assert sum(a != b for a,b in zip(expected, legacy_expected)) == 2

    adapted = WORK / 'arm-inputs' / (NAME + '.mpas')
    adapted.parent.mkdir(exist_ok=True)
    adapted.write_bytes(body.replace('    Raw: ^DWord;\n','')
                        .replace('  Raw := ^DWord(@X);\n', '')
                        .replace('Raw^ :=', 'System.PLongWord(@X)^ :=')
                        .replace('\n', '\r\n').encode('ascii'))
    report = {'operations': operations, 'nearest': expected, 'legacy': legacy_expected,
              'nativeSha256': native['sha256'], 'images': []}
    for name in ('STM32H743VI', 'STM32H723ZG', 'STM32F401RC'):
        target = get_target(name)
        for profile in ('debug', 'release'):
            modes = ('auto', 'soft', 'legacy') if name.startswith('STM32H7') else ('auto', 'soft')
            for mode in modes:
                out = WORK / name / (profile + '-' + mode)
                legacy_mode = mode == 'legacy'
                built = apc.build(adapted, [], out, profile, target=name,
                                  fpu='auto' if legacy_mode else mode, legacy_fpscr=legacy_mode)
                values, _ = execute_target(out, NAME, count, MARKER, target)
                wanted = legacy_expected if legacy_mode else expected
                assert values == wanted, (name, profile, mode, values, wanted)
                disassembly, = out.glob('*.disasm.txt')
                code = disassembly.read_text(encoding='ascii').casefold()
                assert ('vcvt.u32.f32' in code) == (mode != 'soft'), (name, mode)
                report['images'].append({'target': name, 'profile': profile, 'mode': mode,
                                         'sha256': built['sha256'], 'values': values})
                print(name, profile, mode, len(values), 'Word casts matched', flush=True)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
