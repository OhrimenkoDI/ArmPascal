"""Named STM32H743/H723 I2C registers and explicit bit-access policies."""

from .h7_uart_dma_registers import render as render_registers


LIBRARY = 'i2c-registers-h7'
UNIT = 'MikroI2CRegistersH7'
TARGETS = ('STM32H743VI', 'STM32H723ZG')
BASES = {'i2c1': 0x40005400, 'i2c2': 0x40005800, 'i2c3': 0x40005C00, 'i2c4': 0x58001C00}
OFFSETS = {'cr1': 0, 'cr2': 4, 'oar1': 8, 'oar2': 12, 'timingr': 16, 'timeoutr': 20,
           'isr': 24, 'icr': 28, 'pecr': 32, 'rxdr': 36, 'txdr': 40}
REGISTERS = {f'{name}_{reg}': base + offset for name, base in BASES.items() for reg, offset in OFFSETS.items()}
BITS = {'cr1': ('rw', {0, 1, 2, 4, 5, 14, 15}),
        'isr': ('read', {4, 5, 6, 8, 9, 10, 12, 15}),
        'icr': ('action', {4, 5, 8, 9, 10, 12})}
POLICIES = {(f'{name}_{reg}', bit): policy for name in BASES
            for reg, (policy, bits) in BITS.items() for bit in bits}
DATA_REGISTERS = {f'{name}_{reg}' for name in BASES for reg in ('rxdr','txdr')}


def render():
    return render_registers(UNIT, REGISTERS)
