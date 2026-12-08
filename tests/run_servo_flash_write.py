"""Execute linked FlashWrite and FlashRead against a scoped STM32F401 Flash model."""

import argparse
import hashlib
import json
import struct
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn import UC_MODE_MCLASS, UC_MODE_THUMB, UC_PROT_EXEC, UC_PROT_READ
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP,
                               UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M4)

import apc
from compat.corpus import verify_snapshot
from compat.targets import TARGETS
from run_servo_flash_read import FIX, NAME, ROOT, SECTOR_BYTES, SERVO, probe_source, record


WORK = ROOT / 'build/servo-flash-write'
KEYR = 0x40023C04
STATUS = 0x40023C0C
CONTROL = 0x40023C10
KEYS = (0x45670123, 0xCDEF89AB)
LOCK = 1 << 31
BUSY = 1 << 16
START = 1 << 16
PROGRAM = 0x201
CLEAR = 0xF3
WRITE_PROTECT_ERROR = 0x10
ALIGNMENT_ERROR = 0x20
EOP = 1
NEW = 0x10203040
OLD = 0x71727374
ERASED = b'\xff' * SECTOR_BYTES
NATIVE_SHA256 = '80e694f9f626e5987639801cd97c020d96b3f5be2d589ebbf1ef3c05e8db7e50'


class FlashModel:
    def __init__(self, base, sector, fault):
        self.base = base
        self.erase_mode = 0x202 | (sector << 3)
        self.fault = fault
        self.control = LOCK
        self.status = 0
        self.pending_busy = 0
        self.busy_reads = 0
        self.keys = []
        self.operations = []
        self.control_writes = []

    def mmio(self, cpu, access, address, width, value, _):
        assert width == 4, (hex(address), width)
        if access == UC_MEM_READ:
            assert address in (STATUS, CONTROL)
            value = self.control if address == CONTROL else self.status
            if address == STATUS and self.pending_busy:
                value |= BUSY
                self.pending_busy -= 1
                self.busy_reads += 1
            cpu.mem_write(address, struct.pack('<I', value))
        elif address == KEYR:
            assert self.control & LOCK
            assert value == KEYS[len(self.keys) % len(KEYS)]
            self.keys.append(value)
            if value == KEYS[-1]:
                self.control &= ~LOCK
        elif address == STATUS:
            assert value == CLEAR and not self.pending_busy
            self.status &= ~value
        elif address == CONTROL:
            assert not (self.pending_busy or (self.control & LOCK))
            self.control_writes.append(value)
            if value == self.erase_mode | START:
                assert self.control == self.erase_mode
                self.operations.append(('erase', self.base))
                if self.fault == 'erase':
                    self.status = WRITE_PROTECT_ERROR
                else:
                    cpu.mem_write(self.base, ERASED)
                    self.status = EOP
                self.pending_busy = 2
            else:
                assert value in (0, LOCK, PROGRAM, self.erase_mode), hex(value)
            self.control = value & ~START
        else:
            raise AssertionError(hex(address))

    def program(self, cpu, _access, address, width, value, _):
        assert self.control == PROGRAM and self.pending_busy == 0
        assert width == 4 and address % 4 == 0 and self.base <= address <= self.base + SECTOR_BYTES - 4
        old, = struct.unpack('<I', cpu.mem_read(address, width))
        assert old & value == value, (hex(old), hex(value))
        self.operations.append(('program', address, value))
        self.pending_busy = 2
        # The injected third-word error leaves a partial record without its commit marker.
        self.status = ALIGNMENT_ERROR if self.fault == 'program' and len(self.operations) == 3 else EOP


def exercise(target, image, routine_addresses, scenario, *, eager_boolean=False):
    case, start_sector, fault, slot, sequence, error, expected_count, expected_value = scenario
    write, read, last_error, valid_copies = routine_addresses
    flash = target.flash_base
    sector_base = flash + target.flash_bytes - SECTOR_BYTES
    sector_number = 7 if target.name == 'STM32F401RE' else 5
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
    cpu.mem_map(flash, target.flash_bytes)
    cpu.mem_map(target.ram_base, target.ram_bytes)
    cpu.mem_map(0x40023000, 0x1000)
    cpu.mem_write(flash, image)
    cpu.mem_write(sector_base, start_sector)
    cpu.mem_protect(flash, sector_base - flash, UC_PROT_EXEC | UC_PROT_READ)
    model = FlashModel(sector_base, sector_number, fault)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, model.mmio, begin=KEYR, end=CONTROL + 3)
    cpu.hook_add(UC_HOOK_MEM_WRITE, model.program, begin=sector_base, end=sector_base + SECTOR_BYTES - 1)
    buffer = target.ram_base + 0x8000
    return_address = buffer + 0x1000

    def call(entry):
        cpu.reg_write(UC_ARM_REG_R0, buffer)
        cpu.reg_write(UC_ARM_REG_SP, target.stack_top)
        cpu.reg_write(UC_ARM_REG_LR, return_address | 1)
        cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
        cpu.emu_start(entry | 1, return_address, count=6000000)
        assert cpu.reg_read(UC_ARM_REG_PC) == return_address, (target.name, case, hex(entry))
        return bool(cpu.reg_read(UC_ARM_REG_R0))

    cpu.mem_write(buffer, struct.pack('<I', NEW))
    assert call(write) == (error == 0), (target.name, case, model.operations)
    assert cpu.mem_read(last_error, 1)[0] == error, (target.name, case)
    expected_sector = bytearray(start_sector)
    expected_operations = []
    expected_control = []
    if case.startswith('erase'):
        expected_operations.append(('erase', sector_base))
        expected_control += [model.erase_mode, model.erase_mode | START, 0, LOCK]
        if error == 0:
            expected_sector[:] = ERASED
    words = 0 if fault == 'erase' else 4
    if fault == 'program':
        if eager_boolean:
            # Native OR calls the fourth programmer even after the injected status error.
            expected_count, expected_value = 2, NEW
        else:
            words = 3
    if words:
        encoded = record(sequence, NEW)
        start = slot * 16
        expected_sector[start:start + words * 4] = encoded[:words * 4]
        expected_operations.extend(
            ('program', sector_base + start + index * 4, word)
            for index, word in enumerate(struct.unpack('<IIII', encoded)[:words])
        )
        expected_control += [PROGRAM, 0] * words + [LOCK]
    assert model.operations == expected_operations, (target.name, case, model.operations)
    assert model.control_writes == expected_control, (target.name, case, model.control_writes)
    unlocks = 2 if case == 'erase-full' else 1
    assert model.keys == list(KEYS) * unlocks and model.control == LOCK
    assert model.busy_reads == 2 * len(model.operations)
    assert bytes(cpu.mem_read(sector_base, SECTOR_BYTES)) == expected_sector

    cpu.mem_write(buffer, b'\0' * 4)
    assert call(read)
    actual_count, = struct.unpack('<H', cpu.mem_read(valid_copies, 2))
    actual_value, = struct.unpack('<I', cpu.mem_read(buffer, 4))
    assert (actual_count, actual_value) == (expected_count, expected_value)
    assert cpu.mem_read(last_error, 1)[0] == 0
    return dict(case=case, error=error, sector=sector_number, operations=model.operations,
                busyReads=model.busy_reads, unlocks=unlocks, validCopies=actual_count,
                value=actual_value)


def scenarios():
    with_record = record(7, OLD) + ERASED[16:]
    full = b'\0' * (SECTOR_BYTES - 16) + record(91, OLD)
    return (
        ('first-write', ERASED, None, 0, 1, 0, 1, NEW),
        ('append', with_record, None, 1, 8, 0, 2, NEW),
        ('erase-full', full, None, 0, 92, 0, 1, NEW),
        ('program-error', with_record, 'program', 1, 8, 4, 1, OLD),
        ('erase-error', full, 'erase', 0, 92, 3, 1, OLD),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference-bin', type=Path)
    args = parser.parse_args()
    verify_snapshot(SERVO)
    source = probe_source(WORK)
    units = [SERVO / 'uFlash.mpas', SERVO / 'uMCUConfig.mpas']
    results = []
    tests = scenarios()
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        target = TARGETS[name]
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            build = apc.build(source, units, out, profile, target=name, fixes=(FIX,))
            symbols = {parts[2]: int(parts[0], 16)
                       for line in (out / (NAME + '.symbols.txt')).read_text().splitlines()
                       if len(parts := line.split()) == 3}
            addresses = tuple(next(value for key, value in symbols.items() if signature in key)
                              for signature in ('UFLASH_$$_FLASHWRITE$', 'UFLASH_$$_FLASHREAD$',
                                                'UFLASH_$$_FLASHLASTERROR', 'UFLASH_$$_FLASHVALIDCOPIES'))
            image = (out / (NAME + '.bin')).read_bytes()
            assert len(image) < target.flash_bytes - SECTOR_BYTES
            rows = [exercise(target, image, addresses, scenario) for scenario in tests]
            results.append(dict(target=name, profile=profile, imageSha256=build['sha256'], cases=rows))
    native = None
    if args.reference_bin:
        image = args.reference_bin.read_bytes()
        assert hashlib.sha256(image).hexdigest() == NATIVE_SHA256
        addresses = (0x08003B98, 0x08005424, 0x20000196, 0x20000198)
        rows = [exercise(TARGETS['STM32F401CC'], image, addresses, scenario, eager_boolean=True)
                for scenario in tests]
        differing = [row['case'] for arm, row in zip(results[0]['cases'], rows) if arm != row]
        assert differing == ['program-error'], differing
        native = dict(imageSha256=NATIVE_SHA256, cases=rows, differingCases=differing)
    verify_snapshot(SERVO)
    report = dict(status='passed', images=results, reference=native, hardwareAccessed=False)
    (ROOT / 'reports/servo-flash-write.json').write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n'
    )
    print(f'{len(results)} ARM images, {len(tests) * len(results)} model scenarios; native comparison={native is not None}.')


if __name__ == '__main__':
    main()
