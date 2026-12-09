"""Verify Shuttle Mitsubishi's decimal Word and two-byte hex conversions."""
import argparse
import itertools
import json
from hashlib import sha256

import apc
from compat.corpus import sha, verify_snapshot
from run_f767_goz_uart import EXIT, SP, build_machine, read_symbols
from run_f767_shuttle_pwm import EXPECTED, HALT, LISTING, REFERENCE, SNAPSHOT, TARGET
from run_goz_shuttle_dtcm_profile import write_fixture
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_SP)


WORK = apc.ROOT / 'build/f767-shuttle-mitsubishi-conversions'
NAME = 'MitsubishiConversionsProbe'
NATIVE_WORD = 0x08003C08
NATIVE_HEX = 0x08003B10
BUFFER = 0x20003001
SRAM_END = 0x20080000
CANARY = 0xA5
CARDINALITY = 1 << 16
HEX = {digit: int(chr(digit), 16) for digit in b'0123456789ABCDEFabcdef'}


def fixture():
    path = WORK / 'fixtures' / f'{NAME}.mpas'
    path.parent.mkdir(parents=True, exist_ok=True)
    write_fixture(path, f'''program {NAME};
var OutputDigits: array[5] of Char;
    InputDigits: String[2];
    ColorCode: Word;
    Checksum: Byte;
begin
  WordToStrWithZeros(ColorCode,OutputDigits);
  Checksum := HexToByte(InputDigits);
  while true do;
end.
''')
    return path


def invoke(cpu, entry, first, second, third=0, stop=EXIT, *, instruction_limit=250):
    for register, value in ((UC_ARM_REG_LR, EXIT | 1), (UC_ARM_REG_R0, first),
                            (UC_ARM_REG_R1, second), (UC_ARM_REG_R2, third)):
        cpu.reg_write(register, value)
    cpu.emu_start(entry | 1, stop, count=instruction_limit)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop
    if stop == EXIT:
        assert cpu.reg_read(UC_ARM_REG_SP) == SP
    return cpu.reg_read(UC_ARM_REG_R0)


def monitor(cpu, first, last):
    accesses = []

    def observe(machine, access, address, width, value, _):
        if access == UC_MEM_READ:
            accesses.append(('read', address - first, width, bytes(machine.mem_read(address, width)).hex()))
        else:
            accesses.append(('write', address - first, width, value.to_bytes(width,'little').hex()))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe, None, first, last)
    return accesses


def exercise(image, word, hex_byte):
    cpu = build_machine(image)
    formatted = sha256()
    decoded = bytearray()
    for value in range(CARDINALITY):
        cpu.mem_write(BUFFER-1, bytes([CANARY])*8)
        invoke(cpu, word, value, BUFFER, 5)
        output = bytes(cpu.mem_read(BUFFER-1, 8))
        assert output == b'\xA5' + f'{value:05d}'.encode('ascii') + b'\0\xA5', (value, output)
        formatted.update(output[1:-1])
    for high, low in itertools.product(range(256), repeat=2):
        # The two-byte input ends at the mapped SRAM boundary, without a terminator.
        address = SRAM_END-2
        pair = bytes((high, low))
        cpu.mem_write(address, pair)
        result = invoke(cpu, hex_byte, address, 1)
        expected = 16*HEX[high] + HEX[low] if high in HEX and low in HEX else 0
        assert result == expected and bytes(cpu.mem_read(address, 2)) == pair, (pair, result, expected)
        decoded.append(result)
    return {'decimalCases': CARDINALITY, 'hexCases': CARDINALITY,
            'decimalDigest': formatted.hexdigest(), 'hexDigest': sha256(decoded).hexdigest()}


def check_accesses(image, word, hex_byte, halt=None):
    cpu = build_machine(image)
    word_buffer = SRAM_END-6
    word_trace = monitor(cpu, word_buffer, SRAM_END-1)
    accesses = {'decimal': {}, 'hex': {}, 'short': {}}
    for value in (0, 9, 10, 123, 1000, 65535):
        word_trace.clear()
        invoke(cpu, word, value, word_buffer, 5)
        accesses['decimal'][value] = word_trace.copy()
        assert all(operation=='write' and 0<=offset<6 and width==1
                   for operation, offset, width, _ in word_trace), word_trace
    hex_buffer = BUFFER
    hex_trace = monitor(cpu, hex_buffer, hex_buffer+2)
    for pair in (b'aF', b'F\0', b'\0F', b'?0', b'00', b'\xFF\x80'):
        cpu.mem_write(hex_buffer, pair+b'F')
        hex_trace.clear()
        invoke(cpu, hex_byte, hex_buffer, 2)
        assert hex_trace == [('read', i, 1, pair[i:i+1].hex()) for i in range(2)]
        accesses['hex'][pair.hex()] = hex_trace.copy()
    if halt is not None:
        word_trace.clear()
        hex_trace.clear()
        for entry, first, second, third, count in (
            (word, 123, word_buffer, 4, 'decimal-5'),
            (hex_byte, hex_buffer, 0, 0, 'hex-1'),
            (hex_byte, hex_buffer, 0xFFFFFFFF, 0, 'hex-0'),
        ):
            assert invoke(cpu, entry, first, second, third, stop=halt) == 201
            assert not word_trace and not hex_trace
            accesses['short'][count] = 201
            cpu.reg_write(UC_ARM_REG_SP, SP)
    return accesses


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--native-only', action='store_true')
    modes.add_argument('--reuse', action='store_true')
    options = parser.parse_args()
    snapshot = verify_snapshot(SNAPSHOT)
    assert sha(REFERENCE) == EXPECTED['bin'] and sha(LISTING) == EXPECTED['lst']
    archived = REFERENCE.read_bytes()
    expected = exercise(archived, NATIVE_WORD, NATIVE_HEX)
    archived_accesses = check_accesses(archived, NATIVE_WORD, NATIVE_HEX)
    report = {'archiveSha256': EXPECTED['bin'], 'listingSha256': EXPECTED['lst'],
              'native': {**expected, 'accesses': archived_accesses}, 'profiles': {}}
    print('mPARM', expected['decimalCases'], 'decimal and', expected['hexCases'], 'hex cases', flush=True)
    if not options.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            binary = out / f'{NAME}.bin'
            if not options.reuse:
                built = apc.build(fixture(), [], out, profile, target=TARGET.name)
                assert built['sha256'] == sha(binary)
            symbols = read_symbols(out / f'{NAME}.symbols.txt')
            word, = (value for name, value in symbols.items() if '_$$_MIKROWORDTOSTRWITHZEROS$' in name)
            hex_byte, = (value for name, value in symbols.items() if '_$$_MIKROHEXTOBYTE$' in name)
            image = binary.read_bytes()
            observed = exercise(image, word, hex_byte)
            assert observed == expected
            accesses = check_accesses(image, word, hex_byte, halt=symbols[HALT])
            assert accesses['decimal'] == archived_accesses['decimal']
            assert accesses['hex'] == archived_accesses['hex']
            report['profiles'][profile] = {**observed, 'accesses': accesses,
                                           'flashBytes': len(image), 'sha256': sha(binary)}
            print(profile, observed['decimalCases'], 'decimal and', observed['hexCases'],
                  'hex cases plus', len(accesses['short']), 'checked capacity errors', flush=True)
    assert snapshot == verify_snapshot(SNAPSHOT) and sha(REFERENCE) == EXPECTED['bin'] and sha(LISTING) == EXPECTED['lst']
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
