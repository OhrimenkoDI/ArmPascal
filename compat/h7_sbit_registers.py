"""Resolve explicit sbit declarations against selected H7 register profiles."""

from . import h743_exti as exti
from . import h743_flash as flash
from . import h743_sdmmc as sdmmc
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
    for profile in (exti, sdmmc):
        if profile.LIBRARY in libraries:
            result.update(profile.BIT_REGISTERS)
    return result


def implicit_bits(libraries):
    from .sbit_bindings import SBitBinding

    return {name: SBitBinding(name, register, bit, None, -1, -1, False,
                              peripheral=(f'{profile.BIT_REGISTERS[register][0]}.{register}', policy))
            for profile in (exti, sdmmc, flash) if profile.LIBRARY in libraries
            for name, (register, bit, policy) in profile.ALIASES.items()}
