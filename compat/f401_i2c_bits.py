"""STM32F401 I2C1 legacy enable bits. No implicit whole-register writes."""

LIBRARY = 'i2c1-f401'
ALIASES = {'pe_i2c1_cr1_bit': ('I2C1_CR1', 0x40005400, 0)}
ALIASES.update({f'{name}_i2c1_cr2_bit': ('I2C1_CR2', 0x40005404, bit)
                for bit, name in enumerate(('iterren', 'itevten', 'itbufen', 'dmaen'), 8)})


def implicit_bits(libraries):
    from .sbit_bindings import SBitBinding

    if LIBRARY not in libraries:
        return {}
    result = {}
    for name, (register, address, bit) in ALIASES.items():
        # A word at the peripheral bit-band alias reads or writes exactly one bit.
        alias = 0x42000000 + (address - 0x40000000)*32 + bit*4
        result[name] = SBitBinding(name, register, bit, address, -1, -1, False,
                                   peripheral=(f'System.PLongWord(${alias:08X})^', 'bitband'))
    return result
