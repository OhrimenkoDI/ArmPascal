"""Compare archived and generated F32 conversion instructions and FPSCR flags."""

import argparse
import hashlib
import itertools
import json
from pathlib import Path
import random

from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_S0)

from run_f767_g2t_timers import REFERENCE_SHA
from run_f767_goz_uart import FLASH, build_machine, read_symbols


REFERENCE = {'INT32$SINGLE$$LONGINT': 0x0800E642, 'UINT32$SINGLE$$LONGWORD': 0x0800BC70}
FPU_MODES = (0, 0x00400000, 0x00800000, 0x00C00000, 0x03000000)
EXIT = FLASH + 0x200000


def machine(image):
    first_region = 0x20000
    cpu = build_machine(image[:first_region])
    if len(image) > first_region:
        cpu.mem_map(FLASH + first_region, EXIT - FLASH - first_region)
        cpu.mem_write(FLASH + first_region, image[first_region:])
    cpu.reg_write(UC_ARM_REG_C1_C0_2, 0x00F00000)
    cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    cpu.reg_write(UC_ARM_REG_LR, EXIT | 1)
    return cpu


def execute(cpu, start, stop, register, value, mode):
    cpu.reg_write(register, value)
    cpu.reg_write(UC_ARM_REG_FPSCR, mode)
    cpu.emu_start(start | 1, stop, count=20)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop
    return cpu.reg_read(register) & 0xFFFFFFFF, cpu.reg_read(UC_ARM_REG_FPSCR)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native', type=Path)
    parser.add_argument('artifacts', type=Path, nargs='+')
    args = parser.parse_args()
    native = args.native.read_bytes()
    assert hashlib.sha256(native).hexdigest() == REFERENCE_SHA
    reference = machine(native)
    edges = [0, 1, 0x3E800000, 0x3F000000, 0x3FC00000, 0x40200000,
             0x4EFFFFFF, 0x4F000000, 0x4F7FFFFF, 0x4F800000, 0x7F800000,
             0x7FC00000, 0x7FA00000]
    generator = random.Random(767)
    inputs = edges + [item | 0x80000000 for item in edges]
    inputs.extend(generator.getrandbits(32) for i in range(1024))
    cases = list(itertools.product(REFERENCE, inputs, FPU_MODES))
    expected = [execute(reference, REFERENCE[name], REFERENCE[name] + 4, UC_ARM_REG_S0, value, mode)
                for name, value, mode in cases]
    for path in args.artifacts:
        meta = json.loads((path/'build-result.json').read_bytes())
        name = Path(meta['elf']).stem
        image = (path/(name + '.bin')).read_bytes()
        assert hashlib.sha256(image).hexdigest() == meta['sha256']
        symbols = read_symbols(path/(name + '.symbols.txt'))
        candidate = machine(image)
        for (function, value, mode), result in zip(cases, expected):
            target = symbols['APCGOZWINDOWREAL_$$_LEGACYF32TO' + function]
            actual = execute(candidate, target, EXIT, UC_ARM_REG_R0, value, mode)
            assert actual == result, (function, hex(value), hex(mode), actual, result)
        print(json.dumps({'profile': meta['profile'], 'cases': len(cases), 'sha256': meta['sha256']}))


if __name__ == '__main__':
    main()
