"""Verify linked F767 binary32 trig and command conversions against mPARM."""

import argparse
from itertools import product
import json
import math
from pathlib import Path
import random
import re
import struct

from compat.corpus import sha
from run_f767_goz_uart import SP, read_symbols, store
from run_f767_shuttle_main_cycle import Firmware, load_firmware, load_initialized_ram
from run_f767_shuttle_mitsubishi_boardless import EXIT, machine
from run_f767_shuttle_pwm import EXPECTED, REFERENCE
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_S0, UC_ARM_REG_SP, UC_ARM_REG_XPSR)


UNIT = 'APCGOZSHUTTLETRIG'
SETTINGS = (0, 0x00400000, 0x00800000, 0x00C00000, 0x03C00000)
NATIVE_SIN = 0x08002304
NATIVE_COS = 0x080056E4
NATIVE_COMMAND = (0x0800F15C, 0x0800F196)
COMMAND_ARGUMENT = 0x2000F128
COMMAND_COS_SIN = 0x2000F08C
COMMAND_STATUS = 0x2000F0BC
G2T_REFERENCE = REFERENCE.parent.parent / 'GOZ-G2T' / 'G2T.bin'
G2T_SHA = '5d61a34a2e54a3f4a3bf61de1a880bbb2a19f51f90dbd3550caefc15fec629ac'
G2T_SIN = 0x08009050
G2T_COS = 0x0800A7B0
G2T_COMMAND = (0x0800EB18, 0x0800EB52)
G2T_COMMAND_FIELDS = (0x2000F158, 0x2000F094, 0x2000F0EC)


def load_g2t(result_path, result):
    if (result['status'], result['profile'], result['target'], result['dtcmLayout']) != (
        'passed', 'release', 'STM32F767ZI', 'goz-g2t',
    ) or result['fixedDTCMRecord'] != {'address': 0x2000F000, 'bytes': 1208}:
        raise ValueError(f'Expected a complete GOZ-G2T Release in {result_path}')
    project = result['legacyProject']
    if len(project['sources']) != 35 or project['excludedUnits']:
        raise ValueError(f'Expected all 35 GOZ-G2T modules in {result_path}')
    out = result_path.parent
    image_path = out / 'G2T.bin'
    image = image_path.read_bytes()
    if (len(image), sha(image_path)) != (result['flashBytes'], result['sha256']):
        raise ValueError(f'G2T.bin does not match {result_path}')
    stats = json.loads((out / result['statistics']['json']).read_bytes())
    symbols = read_symbols(out / 'G2T.symbols.txt')
    functions = {row['address']: row['name'] for row in stats['functions']}
    return Firmware(result, image, symbols, stats['sections'], functions)



def binary32(value):
    return struct.unpack('<I', struct.pack('<f', value))[0]


def input_patterns():
    special = (0, 0x80000000, 1, 0x80000001, 0x007FFFFF, 0x807FFFFF, 0x00800000, 0x80800000,
               0x7F7FFFFF, 0xFF7FFFFF, 0x7F800000, 0xFF800000, 0x7FC12345, 0x7FA12345,
               0xFFC12345, 0xFFA12345)
    quarters = [binary32(n * math.pi / 4) for n in range(-48, 49)]
    adjacent = [angle + offset for angle, offset in product(quarters, range(-10, 11)) if angle + offset >= 0]
    degrees = [binary32(math.radians(degree)) for degree in range(-720, 721)]
    rng = random.Random(20261209)
    arbitrary = [rng.getrandbits(32) for _ in range(10_000)]
    return tuple(dict.fromkeys((*special, *adjacent, *degrees, *arbitrary)))


def prepare(image):
    cpu = machine(image)
    cpu.reg_write(UC_ARM_REG_C1_C0_2, 0x00F00000)
    cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    return cpu


def run(cpu, span, settings, argument, register):
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    cpu.reg_write(UC_ARM_REG_SP, SP)
    cpu.reg_write(UC_ARM_REG_LR, EXIT | 1)
    cpu.reg_write(UC_ARM_REG_FPSCR, settings)
    cpu.reg_write(register, argument)
    entry, stop = span
    cpu.emu_start(entry | 1, stop, count=3000)
    assert (cpu.reg_read(UC_ARM_REG_PC), cpu.reg_read(UC_ARM_REG_SP)) == (stop, SP), (
        f'{entry:08x}', f'{argument:08x}',
    )
    return cpu.reg_read(register), cpu.reg_read(UC_ARM_REG_FPSCR)


def command_span(path):
    disassembly = path.read_text(encoding='utf-8')
    function = disassembly.split('<UMAINCYCLE_$$_MAINCYCLE>:', 1)[1].split('\n\n0', 1)[0]
    code = [(int(addr, 16), op, operand) for addr, op, operand in
            re.findall(r'^\s*([0-9a-f]+):\t[0-9a-f ]+\t([a-z0-9.]+)\s*(.*)$', function, re.M)]
    cos, = (i for i, (_, op, operand) in enumerate(code) if op == 'bl' and f'<{UNIT}_$$_LEGACYCOS' in operand)
    sin, = (i for i, (_, op, operand) in enumerate(code) if op == 'bl' and f'<{UNIT}_$$_LEGACYSIN' in operand)
    assert cos < sin
    assert [op for _, op, _ in code[cos-5:cos]] == ['vldr', 'ldr', 'vldr', 'vmul.f32', 'vmov']
    assert re.fullmatch(r's\d+,\s*\[r0\]', code[cos-5][2].strip())
    assert [op for _, op, _ in code[sin+1:sin+6]] == ['ldr', 'str', 'movs', 'ldr', 'str']
    return code[cos-5][0], code[sin+6][0]


def command(cpu, span, settings, value, fields):
    argument, cos_sin, status_address = fields
    store(cpu, argument, value)
    for address in (cos_sin, cos_sin + 4, status_address):
        store(cpu, address, 0xA5A5A5A5)
    _, fpscr = run(cpu, span, settings, argument, UC_ARM_REG_R0)
    cosine_sine = struct.unpack('<II', cpu.mem_read(cos_sin, 8))
    status = struct.unpack('<I', cpu.mem_read(status_address, 4))[0]
    assert status == 255, (span, value, status)
    return *cosine_sine, fpscr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build_result', type=Path)
    args = parser.parse_args()
    result = json.loads(args.build_result.read_bytes())
    if result['dtcmLayout'] == 'goz-g2t':
        candidate = load_g2t(args.build_result, result)
        project = 'G2T'
        reference, reference_sha = G2T_REFERENCE, G2T_SHA
        sine, cosine = G2T_SIN, G2T_COS
        command_native, fields = G2T_COMMAND, G2T_COMMAND_FIELDS
    else:
        candidate = load_firmware(args.build_result)
        project = 'G3D'
        reference, reference_sha = REFERENCE, EXPECTED['bin']
        sine, cosine = NATIVE_SIN, NATIVE_COS
        command_native = NATIVE_COMMAND
        fields = COMMAND_ARGUMENT, COMMAND_COS_SIN, COMMAND_STATUS
    assert sha(reference) == reference_sha
    native = prepare(reference.read_bytes())
    adapted = prepare(candidate.image)
    load_initialized_ram(adapted, candidate)
    assert 'fpc_sin_real' not in candidate.symbols and 'fpc_cos_real' not in candidate.symbols
    targets = [(native_addr, candidate.symbols[f'{UNIT}_$$_LEGACY{name}$SINGLE$$SINGLE'])
               for name, native_addr in (('SIN', sine), ('COS', cosine))]
    if project == 'G2T':
        stats = json.loads((args.build_result.parent / result['statistics']['json']).read_bytes())
        target_set = {address for _, address in targets}
        sites = {f['name']: sum(c.get('target') in target_set for c in f['calls'])
                 for f in stats['functions'] if not f['name'].startswith(UNIT)}
        assert {name: count for name, count in sites.items() if count} == {
            'UMAINCYCLE_$$_MAINCYCLE': 2,
            'UTRACK_$$_TRACKFIND$$LONGBOOL': 2,
            'ULIGHTHOUSE_$$_ADDPRIMITIVE$array_of_BYTE': 4,
            'ULIGHTHOUSE_$$_FINDLIGHTHOUSE$TRECSTARG2T': 5,
            'USICKDATA_$$_FINDSTAR$TUDPBUF$TRECSTARG2T$TARSTARRES': 1,
            'UNAVICAM_$$_FINDCAMHOUSE$TGLS621$BYTE$$LONGBOOL': 10,
        }
    inputs = input_patterns()
    settings_inputs = tuple(product(SETTINGS, inputs))
    for (settings, value), (archive_addr, new_addr) in product(settings_inputs, targets):
        expected = run(native, (archive_addr, EXIT), settings, value, UC_ARM_REG_S0)
        actual = run(adapted, (new_addr, EXIT), settings, value, UC_ARM_REG_R0)
        assert actual == expected, (hex(new_addr), hex(settings), hex(value), expected, actual)

    span = command_span(args.build_result.parent / f'{project}.disasm.txt')
    for settings, value in settings_inputs:
        expected = command(native, command_native, settings, value, fields)
        actual = command(adapted, span, settings, value, fields)
        assert actual == expected, (hex(settings), hex(value), expected, actual)
    print(json.dumps({
        'flashBytes': candidate.result['flashBytes'],
        'candidateSha256': candidate.result['sha256'],
        'inputs': len(inputs),
        'fpscrSettings': len(SETTINGS),
        'trigCallsPerImage': len(settings_inputs) * len(targets),
        'cmdDirectCases': len(settings_inputs),
        'candidateCmdDirectSpan': [hex(v) for v in span],
    }, indent=2))


if __name__ == '__main__':
    main()
