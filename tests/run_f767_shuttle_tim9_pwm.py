"""Compare GOZ-Shuttle's two TIM9 PWM starts with the archived machine code."""
import argparse
import json
import struct

import apc
from compat.corpus import sha, verify_snapshot
from run_f767_goz_pwm import AHB1_ENABLE, monitor
from run_f767_goz_uart import EXIT, FLASH, build_machine, load, read_symbols, store
from run_f767_shuttle_pwm import EXPECTED, HALT, LISTING, PATTERNS, REFERENCE, SNAPSHOT, TARGET, projected
from run_goz_shuttle_dtcm_profile import write_fixture
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1


WORK = apc.ROOT / 'build/f767-shuttle-tim9-pwm'
NAME = 'GozShuttleTim9PwmProbe'
TIM9 = 0x40014000
GPIOE = 0x40021000
ARCHIVED_ENTRY = 0x0800C32C
ARCHIVED_DESCRIPTORS = (0x0801ABC8, 0x0801AA84)
REGISTERS = (
    AHB1_ENABLE,
    GPIOE, GPIOE+4, GPIOE+8, GPIOE+12, GPIOE+0x20, GPIOE+0x24,
    TIM9, TIM9+0x0C, TIM9+0x10, TIM9+0x18, TIM9+0x20, TIM9+0x24,
    TIM9+0x28, TIM9+0x2C, TIM9+0x34, TIM9+0x38, TIM9+0x44,
)
SEQUENCES = ((0,), (1,), (0, 1))


def fixture():
    path = WORK / 'fixtures' / f'{NAME}.mpas'
    path.parent.mkdir(parents=True, exist_ok=True)
    write_fixture(path, f'''program {NAME};
begin
  PWM_TIM9_Start(_PWM_CHANNEL1,@_GPIO_MODULE_TIM9_PE5);
  PWM_TIM9_Start(_PWM_CHANNEL2,@_GPIO_MODULE_TIM9_PE6);
  while true do;
end.
''')
    return path


def seeded(image, pattern):
    cpu = build_machine(image)
    for address in REGISTERS:
        store(cpu, address, pattern)
    return cpu


def invoke(cpu, entry, channel, descriptor, stop=EXIT):
    cpu.reg_write(UC_ARM_REG_R0, channel)
    cpu.reg_write(UC_ARM_REG_R1, descriptor)
    cpu.reg_write(UC_ARM_REG_LR, EXIT | 1)
    cpu.emu_start(entry | 1, stop, count=3000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop


def expected_registers(initial, channel, native):
    result = initial.copy()
    pin = 5 + channel
    pair = 3 << (2 * pin)
    shift = 4 * pin
    result[AHB1_ENABLE] |= 1 << 4
    result[GPIOE] = (result[GPIOE] & ~pair) | (2 << (2 * pin))
    result[GPIOE+4] &= ~(1 << pin)
    result[GPIOE+8] |= pair
    result[GPIOE+12] &= ~pair
    result[GPIOE+0x20] = (result[GPIOE+0x20] & ~(15 << shift)) | (3 << shift)
    result[TIM9] |= 1
    result[TIM9+0x20] |= 1 << (4 * channel)
    mode_mask = (0xE4, 0xE4FF)[channel]
    result[TIM9+0x18] = (result[TIM9+0x18] & mode_mask) | (0x60 << (8 * channel))
    if native:
        result[TIM9+0x44] |= 0x8000
    return result


def exercise(image, entry, descriptors, native):
    outcomes = {}
    for pattern in PATTERNS:
        for channels in SEQUENCES:
            cpu = seeded(image, pattern)
            observed = monitor(cpu)
            expected = dict.fromkeys(REGISTERS, pattern)
            trace = []
            previous_count = 0
            for channel in channels:
                invoke(cpu, entry, channel, descriptors[channel])
                transaction = observed[previous_count:]
                prefix = projected(transaction, TIM9, 'mparm' if native else 'arm', expected[TIM9+0x44])
                expected = expected_registers(expected, channel, native)
                assert {address: load(cpu, address) for address in REGISTERS} == expected
                trace.append({'raw': transaction, 'comparable': prefix})
                previous_count = len(observed)
            if channels == (0, 1):
                assert expected[TIM9+0x20] & 0x11 == 0x11
                assert expected[TIM9+0x18] & 0x6060 == 0x6060
                assert expected[GPIOE+0x20] & 0x0FF00000 == 0x03300000
            suffix = ''.join(str(channel + 1) for channel in channels)
            outcomes[f'ch{suffix}-{pattern:08x}'] = trace
    return outcomes


def reject(image, entry, descriptors, halt):
    cases = (
        (0, descriptors[1], 'ch1-pe6'), (1, descriptors[0], 'ch2-pe5'),
        (0, 0, 'ch1-nil'), (1, 0, 'ch2-nil'),
        (2, descriptors[0], 'ch3'), (255, descriptors[1], 'ch255'),
    )
    pattern = 0xA5A5A5A5
    for channel, descriptor, _ in cases:
        cpu = seeded(image, pattern)
        trace = monitor(cpu)
        invoke(cpu, entry, channel, descriptor, halt)
        assert cpu.reg_read(UC_ARM_REG_R0) == 205 and not trace
        assert all(load(cpu, address) == pattern for address in REGISTERS)
    return [label for _, _, label in cases]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--native-only', action='store_true')
    modes.add_argument('--reuse', action='store_true')
    opt = parser.parse_args()
    snapshot = verify_snapshot(SNAPSHOT)
    assert sha(REFERENCE) == EXPECTED['bin'] and sha(LISTING) == EXPECTED['lst']
    image = REFERENCE.read_bytes()
    for pin, descriptor in zip((5, 6), ARCHIVED_DESCRIPTORS):
        assert struct.unpack_from('<II', image, descriptor-FLASH) == (0x340 | pin, 0xFFFFFFFF)
        assert struct.unpack_from('<I', image, descriptor-FLASH+52) == (0x1018,)
    assert struct.unpack_from('<I', image, ARCHIVED_ENTRY-FLASH+24) == (TIM9,)
    native = exercise(image, ARCHIVED_ENTRY, ARCHIVED_DESCRIPTORS, True)
    result = {'archiveSha256': EXPECTED['bin'], 'listingSha256': EXPECTED['lst'],
              'native': native, 'profiles': {}}
    print(len(native), 'archived TIM9 scenarios')
    if not opt.native_only:
        for profile in ('debug', 'release'):
            out = WORK / profile
            binary = out / f'{NAME}.bin'
            if not opt.reuse:
                built = apc.build(fixture(), [], out, profile, target=TARGET.name, libraries=['pwm-goz-f767'])
                assert built['sha256'] == sha(binary)
            image = binary.read_bytes()
            symbols = read_symbols(out / f'{NAME}.symbols.txt')
            entry = symbols['MIKROPWMGOZF767_$$_PWM_TIM9_START$BYTE$POINTER']
            descriptors = tuple(symbols[f'TC_$MIKROPWMGOZF767_$$__GPIO_MODULE_TIM9_PE{pin}'] for pin in (5, 6))
            observed = exercise(image, entry, descriptors, False)
            for key, transactions in observed.items():
                for compiled, archived in zip(transactions, native[key], strict=True):
                    assert compiled['comparable'] == archived['comparable'], (key, compiled, archived)
            rejected = reject(image, entry, descriptors, symbols[HALT])
            result['profiles'][profile] = {'flashBytes': len(image), 'sha256': sha(binary),
                                           'traces': observed, 'rejected': rejected}
            print(profile, len(observed), 'matched scenarios and', len(rejected), 'safe rejections')
    assert snapshot == verify_snapshot(SNAPSHOT) and sha(REFERENCE) == EXPECTED['bin'] and sha(LISTING) == EXPECTED['lst']
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / 'results.json').write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
