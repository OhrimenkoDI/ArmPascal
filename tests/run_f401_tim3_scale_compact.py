"""Verify the bounded 40-bit TIM3 compare product on ARM and in GozStend."""

import itertools
import json
import math
import random
import struct
from unittest.mock import patch

from compat.targets import TARGETS
import run_f401_float_format_compact as baseline
import run_goz_f401_pwm_cases as pwm
import run_goz_f401_tim3 as tim3
import run_tim3_registers as registers
from run_systick_legacy import sha
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_FPSCR, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP)


ROOT = tim3.ROOT
WORK = ROOT / 'build/parallel-f401-size/tim3-scale'
REPORT = ROOT / 'reports/f401-tim3-scale-compact.json'
FUNCTION = 'MIKROTIM3REGISTERSF401_$$_APCTIM3SCALEDCOUNT$LONGWORD$SINGLE$$LONGWORD'
KERNEL = 'MIKROTIM3REGISTERSF401_$$_SHIFTPRODUCT40$LONGWORD$LONGWORD$LONGWORD$$LONGWORD'
FPSCR_VALUES = (0, 0x00400000, 0x00800000, 0x00C00000)


def samples():
    factors = [exponent << 23 | fraction
               for exponent in range(109, 145)
               for fraction in (0, 1, 0x3fffff, 0x400000, 0x7ffffe, 0x7fffff)]
    factors += [0, 1, 0x7fffff, 0x800000, 0x80000000, 0x80000001, 0xbf800000,
                0x7f7fffff, 0x7f800000, 0x7f800001, 0x7fc00000, 0xff800000]
    operands = (0, 1, 2, 255, 256, 2000, 2001, 32767, 32768, 65534, 65535, 65536, 0xffffffff)
    values = list(itertools.product(operands, factors))
    random_words = random.Random(401)
    for _ in range(256):
        values.append((random_words.randrange(1 << 16),
                       random_words.randrange(111 << 23, 143 << 23)))
    return values


def compare_value(operand, bits):
    value, = struct.unpack('<f', struct.pack('<I', bits))
    if operand > 65535 or (bits >> 31) or not math.isfinite(value):
        return None
    numerator, denominator = value.as_integer_ratio()
    result = operand * numerator // denominator
    return result if result <= 65535 else None


def value_probe(folder, target, cases):
    image = folder / f'{registers.NAME}.bin'
    symbols = tim3.full.symbols_at(image.with_suffix('.symbols.txt'))
    stop = symbols['PASCALMAIN']
    cpu, _ = tim3.full.adxl.prepare_image(image.read_bytes(), target,
                                         flash_base=target.flash_base, stop_before=stop)
    stack = cpu.reg_read(UC_ARM_REG_SP)
    halted = False

    def halt(uc, address, width, user):
        nonlocal halted
        assert uc.reg_read(UC_ARM_REG_R0) == 214
        halted = True
        uc.emu_stop()

    halt_address = symbols['SYSTEM_$$_HALT$LONGINT']
    cpu.hook_add(UC_HOOK_CODE, halt, begin=halt_address, end=halt_address)
    accepted = rejected = 0
    for index, (operand, bits) in enumerate(cases):
        expected = compare_value(operand, bits)
        fpscr = FPSCR_VALUES[index % len(FPSCR_VALUES)]
        halted = False
        for register, value in ((UC_ARM_REG_R0, operand), (UC_ARM_REG_R1, bits),
                                (UC_ARM_REG_LR, stop | 1), (UC_ARM_REG_SP, stack),
                                (UC_ARM_REG_FPSCR, fpscr)):
            cpu.reg_write(register, value)
        cpu.emu_start(symbols[FUNCTION] | 1, stop, count=500)
        detail = (target.name, operand, hex(bits), expected, halted)
        assert cpu.reg_read(UC_ARM_REG_FPSCR) == fpscr, detail
        if expected is None:
            assert halted, detail
            rejected += 1
        else:
            assert not halted and cpu.reg_read(UC_ARM_REG_PC) == stop, detail
            assert cpu.reg_read(UC_ARM_REG_SP) == stack, detail
            assert cpu.reg_read(UC_ARM_REG_R0) == expected, detail
            accepted += 1
    return {'accepted': accepted, 'rejected': rejected}


def routine_stats(folder):
    stats = json.loads((folder / 'build-statistics.json').read_bytes())
    routines = stats['functions']
    count, = (routine for routine in routines if routine['name'] == FUNCTION)
    kernel = next((routine['instructionBytes'] for routine in routines if routine['name'] == KERNEL), 0)
    names = {routine['address']: routine['name'] for routine in routines}
    return {'instructionBytes': count['instructionBytes'], 'kernelInstructionBytes': kernel,
            'totalInstructionBytes': count['instructionBytes'] + kernel,
            'directCalls': [names[site['target']] for site in count['calls'] if site.get('target') in names]}


def compare_goz():
    native = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    inputs = ROOT / native['runPath'] / 'inputs'
    for name, digest in native['sourceHashes'].items():
        assert sha(inputs / name) == digest, name
    saved = json.loads(baseline.REPORT.read_bytes())
    before = {row['profile']: row for row in saved['gozstend']}
    with patch.object(tim3, 'WORK', WORK / 'gozstend'):
        profiles = tim3.compare_images(tim3.BASELINE, inputs / 'F401.mppar', extra_fixes=[pwm.FIX])
    for result in profiles:
        profile = result['profile']
        original = before[profile]
        old_out = baseline.WORK / 'gozstend' / profile
        new_out = WORK / 'gozstend' / profile
        assert sha(old_out / 'MyProject.bin') == original['imageSha256']
        assert result['traceSha256'] == original['traceSha256']
        assert result['staticRamBytes'] == original['staticRamBytes']
        old, new = routine_stats(old_out), routine_stats(new_out)
        assert result['flashBytes'] < original['flashBytes']
        assert new['totalInstructionBytes'] < old['totalInstructionBytes']
        assert 'fpc_shr_qword' in old['directCalls']
        assert 'fpc_shr_qword' not in new['directCalls']
        result.pop('beforeFlashBytes')
        result.update(oldFlashBytes=original['flashBytes'], oldImageSha256=original['imageSha256'],
                      oldScaledCount=old, scaledCount=new)
        print(profile, old, '->', new, original['flashBytes'], '->', result['flashBytes'], 'bytes', flush=True)
    return profiles


def verify_registers():
    report = {'images': [], 'negative': []}
    with patch.object(registers, 'WORK', WORK / 'registers'):
        registers.arm_check(report, registers.build_input())
        cases = samples()
        for row in report['images']:
            target = TARGETS[row['target']]
            out = registers.WORK / target.name / row['profile']
            row.update(value_probe(out, target, cases))
            print(target.name, row['profile'], len(cases), 'scale cases passed', flush=True)
        registers.negative(report)
    return report


def main():
    report = {'status': 'passed', 'hardwareAccessed': False,
              'gozstend': compare_goz(), 'probes': verify_registers()}
    REPORT.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
