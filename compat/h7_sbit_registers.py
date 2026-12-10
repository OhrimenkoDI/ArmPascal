"""Resolve explicit sbit declarations against selected H7 register profiles."""

from . import h7_i2c_registers as i2c
from . import h7_uart_dma_registers as uart_dma


def selected_registers(libraries):
    result = {}
    if i2c.LIBRARY in libraries:
        result.update((name, (i2c.UNIT, {})) for name in i2c.REGISTERS)
        for (name, bit), policy in i2c.POLICIES.items():
            result[name][1][bit] = policy
    if uart_dma.LIBRARY in libraries:
        result.update((name, (uart_dma.UNIT, {})) for name in uart_dma.REGISTERS)
        for name, bit, policy in uart_dma.ALIASES.values():
            if name in uart_dma.REGISTERS:
                result[name][1][bit] = policy
    return result
