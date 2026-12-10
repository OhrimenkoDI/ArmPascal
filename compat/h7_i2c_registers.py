"""Named STM32H743/H723 I2C registers and explicit bit-access policies."""

from .h7_uart_dma_registers import render as render_registers


LIBRARY = 'i2c-registers-h7'
UNIT = 'MikroI2CRegistersH7'
TARGETS = ('STM32H743VI', 'STM32H723ZG')
BASES = {'i2c1': 0x40005400, 'i2c2': 0x40005800, 'i2c3': 0x40005C00, 'i2c4': 0x58001C00}
OFFSETS = {'cr1': 0, 'cr2': 4, 'oar1': 8, 'oar2': 12, 'timingr': 16, 'timeoutr': 20,
           'isr': 24, 'icr': 28, 'pecr': 32, 'rxdr': 36, 'txdr': 40}
REGISTERS = {f'{name}_{reg}': base + offset for name, base in BASES.items() for reg, offset in OFFSETS.items()}
BITS = {'cr1': ('rw', {'pe':0,'txie':1,'rxie':2,'nackie':4,'stopie':5,'tcie':6,
                      'txdmaen':14,'rxdmaen':15}),
        'isr': ('read', {'nackf':4,'stopf':5,'tc':6,'berr':8,'arlo':9,'ovr':10,'timeout':12,'busy':15}),
        'icr': ('action', {'nackcf':4,'stopcf':5,'berrcf':8,'arlocf':9,'ovrcf':10,'timoutcf':12})}
POLICIES = {(f'{name}_{reg}', bit): policy for name in BASES
            for reg, (policy, bits) in BITS.items() for bit in bits.values()}
ALIASES = {f'{field}_{name}_{reg}_bit':(f'{name}_{reg}',bit,policy)
           for name in BASES for reg,(policy,bits) in BITS.items() for field,bit in bits.items()}
OWNED = frozenset(REGISTERS) | frozenset(ALIASES)
DATA_REGISTERS = {f'{name}_{reg}' for name in BASES for reg in ('rxdr','txdr')}


def render():
    return render_registers(UNIT, REGISTERS)
