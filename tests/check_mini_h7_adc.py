"""Verify native ADC register traffic and the original SDK arithmetic on ARM."""
import re
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tests'), str(ROOT/'tmp'/'testdeps')]
from build_mini_h743_pascal import build, project_variants, H7_TARGETS
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_XPSR

FLASH, RAM, ADC, RCC = 0x08000000, 0x24000000, 0x58026000, 0x58024400
SAMPLES = (65535, 23831, 12000, 22000)


def verify(output, revision):
    image = (output/'arm_pascal.bin').read_bytes()
    symbols = dict((name, int(addr, 16)) for addr, name in re.findall(
        r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', (output/'arm_pascal.symbols.txt').read_text(), re.M))
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    for base, size in [(FLASH, 0x200000), (RAM, 0x80000), (0x58000000, 0x30000), (0x5C001000, 0x1000)]:
        cpu.mem_map(base, size)
    cpu.mem_write(FLASH, image)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)

    def get(addr):
        return int.from_bytes(cpu.mem_read(addr, 4), 'little')

    def put(addr, value):
        cpu.mem_write(addr, struct.pack('<I', value))

    put(0x5C001000, revision << 16 | 0x450)
    tick = symbols['U_$STM32H7XX_HAL_$$_UWTICK']
    conversions, writes, reads = [], [], []

    def registers(machine, action, addr, size, value, _):
        assert size == 4, (hex(addr), size)
        if action == UC_MEM_READ:
            if addr == tick:
                put(addr, get(addr)+1)
            elif addr == RCC:
                put(addr, get(addr) | ((get(addr) & (1 << 28)) << 1))
            elif addr == ADC+8:
                raw = get(addr)
                put(addr, raw & ~(0x80000000 | 4 | (3 if raw & 2 else 0)))
            elif addr == ADC:
                put(addr, 1 | (4 if len(conversions) > len(reads) else 0))
            elif addr == ADC+0x40:
                put(addr, SAMPLES[len(reads)])
                reads.append(addr)
            return
        writes.append((addr, value))
        if addr == ADC+8 and value & 4:
            conversions.append(value)

    for start, stop in ((0x58000000, 0x5802FFFF), (tick, tick+3)):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, registers, begin=start, end=stop)

    def call(name, *arguments):
        entry, = [addr for symbol, addr in symbols.items() if f'_$$_{name}' in symbol]
        stop = RAM + 0x70000
        cpu.reg_write(UC_ARM_REG_SP, RAM + 0x80000)
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1), arguments):
            cpu.reg_write(reg, value)
        cpu.emu_start(entry | 1, stop, count=100_000)

    values, converted = RAM+0x10000, RAM+0x10100
    call('MX_ADC3_INIT')
    call('HAL_ADCEX_CALIBRATION_START')
    call('ADC_READVALUES', values)
    call('ADC_CONVERTVALUES', values, converted)
    assert len(conversions) == len(reads) == 4
    assert struct.unpack('<4H', cpu.mem_read(values, 8)) == SAMPLES
    pc2, ref, temp, battery = [value * 3300 // 65535 for value in SAMPLES]
    assert struct.unpack('<4i', cpu.mem_read(converted, 16)) == (pc2, ref, int((temp-620)/2)+30, battery*4)
    assert get(ADC+0x30) == 3 | (19 << 12) | (18 << 18) | (17 << 24)
    assert get(ADC+0x1C) == 1 | (7 << 17)
    assert get(ADC+0x0C) == 1 << 16
    divisor = 6 if revision < 0x2000 else 4
    assert (RCC+0x40, 59 | ((divisor-1) << 9) | (1 << 16) | (1 << 24)) in writes
    assert not get(ADC+8) & 1
    loads = re.findall(r'^LOAD .+\\([^\\]+)$', (output/'arm_pascal.map').read_text(), re.M)
    assert {'main.o', 'adc.o', 'lcd.o', 'st7735.o', 'startup.o'} <= set(loads)
    assert all(not obj.endswith(('.a', '.c.o')) for obj in loads)


def main():
    project = '07-ADC_Test'
    for target in H7_TARGETS:
        for variant in project_variants(project, target):
            for profile in ('debug', 'release'):
                output = ROOT/'build'/'mini-h7-adc'/target/variant/profile
                build(project, variant, profile, output, target=target)
                for revision in (0x1003, 0x2003):
                    verify(output, revision)
                assert f"LCDPanel = {int('1_8' in variant)};" in (output/'lcd_build_config.pas').read_text()
                print(f'{target}/{variant}/{profile}: ADC3 sequence, calibration, arithmetic and map passed')


if __name__ == '__main__':
    main()
