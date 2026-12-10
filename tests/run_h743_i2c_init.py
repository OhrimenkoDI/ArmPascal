"""Verify H743 I2C register writes and BDMA address lowering on Cortex-M7."""

import json
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.targets import get_target
from run_f767_goz_uart import read_symbols


WORK = apc.ROOT / 'build/h743-i2c-init'
NAME = 'H743I2CProbe'
TARGET = get_target('STM32H743VI')
MARKER = 0x600D1240
RCC, GPIOB, GPIOD = 0x58024400, 0x58020400, 0x58020C00
I2C1, I2C2, I2C4, BDMA = 0x40005400, 0x40005800, 0x58001C00, 0x58025400
LIBRARIES = ('uart-dma-registers-h7', 'i2c-registers-h7', 'i2c-init-h743')

SOURCE = f"""program {NAME};
var Results: array[0..8] of DWord;
begin
  Results[8] := 0;
  RCC_D2CFGR := $40;
  RCC_D3CFGR := $50;
  I2C1_Init_Advanced(100000, @_GPIO_MODULE_I2C1_PB89);
  I2C2_Init_Advanced(100000, @_GPIO_MODULE_I2C2_PB10_11);
  I2C4_Init_Advanced(100000, @_GPIO_MODULE_I2C4_PD12_13);
  TCIE_I2C1_CR1_bit := 1;
  NACKCF_I2C4_ICR_bit := 1;
  BDMAEN_bit := 1;
  BDMA_CPAR2 := @I2C4_RXDR;
  Results[0] := I2C1_CR1;
  Results[1] := I2C1_TIMINGR;
  Results[2] := I2C2_CR1;
  Results[3] := I2C2_TIMINGR;
  Results[4] := I2C4_CR1;
  Results[5] := I2C4_TIMINGR;
  Results[6] := BDMA_CPAR2;
  Results[7] := RCC_APB4ENR;
  Results[8] := {MARKER};
  while true do;
end.
"""
EXPECTED = (0x41, 0x20D43535, 1, 0x20D43535, 1, 0x10932727,
            0x58001C24, 0x80, MARKER)


def verify(out):
    symbols = read_symbols(out / (NAME + '.symbols.txt'))
    address, = (value for name, value in symbols.items() if name.endswith('RESULTS'))
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base, size in ((TARGET.flash_base, TARGET.flash_bytes), (TARGET.ram_base, TARGET.ram_bytes),
                       (0x58020000, 0x6000), (0x40005000, 0x1000), (0x58001000, 0x1000),
                       (0xE000E000, 0x2000)):
        cpu.mem_map(base, size)
    blob = (out / (NAME + '.bin')).read_bytes()
    cpu.mem_write(TARGET.flash_base, blob)
    stack, reset = struct.unpack_from('<II', blob)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    clears = []

    def observe(machine, operation, touched, width, value, _):
        if touched == I2C4 + 0x1C:
            clears.append((width, value if operation != UC_MEM_READ else None))
        if touched == address + 32 and value == MARKER:
            machine.emu_stop()

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe)
    cpu.emu_start(reset, 0, count=400000)
    assert struct.unpack('<9I', cpu.mem_read(address, 36)) == EXPECTED
    assert clears == [(4, 0x3F38), (4, 0x10)], clears

    def word(address):
        return struct.unpack('<I', cpu.mem_read(address, 4))[0]

    assert word(RCC + 0xE0) == 0x20000A
    assert word(RCC + 0xE8) == 0x600000
    assert word(RCC + 0xF4) == 0x80
    assert word(GPIOB + 4) == 0xF00
    assert word(GPIOD + 4) == 0x3000
    assert word(GPIOB + 0x24) == 0x4444
    assert word(GPIOD + 0x24) == 0x00440000
    assert word(BDMA + 0x24) == 0x58001C24
    return {'registers': EXPECTED, 'i2c4FlagClears': clears}


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    results = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        built = apc.build(source, [], out, profile, target=TARGET.name, libraries=LIBRARIES)
        results[profile] = {'sha256': built['sha256'], **verify(out)}
        print(profile, 'H743 I2C1/2/4 timing, pin routes, direct flag clears and BDMA address verified')
    (WORK / 'results.json').write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
