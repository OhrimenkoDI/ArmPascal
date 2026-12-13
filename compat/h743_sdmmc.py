"""STM32H743 SDMMC1 registers used by the legacy command and IDMA paths."""

from .h7_uart_dma_registers import render as render_registers


LIBRARY = 'sdmmc-registers-h743'
UNIT = 'MikroSDMMCRegistersH743'
BASE = 0x52007000
OFFSETS = {
    'power': 0x00, 'clkcr': 0x04, 'argr': 0x08, 'cmdr': 0x0C,
    'respcmdr': 0x10, 'resp1r': 0x14, 'resp2r': 0x18, 'resp3r': 0x1C, 'resp4r': 0x20,
    'dtimer': 0x24, 'dlenr': 0x28, 'dctrl': 0x2C, 'star': 0x34, 'icr': 0x38, 'maskr': 0x3C,
    'idmactrlr': 0x50, 'idmabase0r': 0x58,
}
REGISTERS = {f'sdmmc1_{name}': BASE + offset for name, offset in OFFSETS.items()}
REGISTERS['apcsdmmc_scb_ccr'] = 0xE000ED14
BIT_REGISTERS = {
    'rcc_ahb3enr': ('MikroClockRegistersH7', {16: 'clock'}),
    'rcc_ahb3rstr': ('MikroClockRegistersH7', {16: 'rw'}),
    'gpioc_moder': ('MikroClockRegistersH7', {26: 'rw', 27: 'rw'}),
    'gpioc_pupdr': ('MikroClockRegistersH7', {26: 'rw', 27: 'rw'}),
    'gpiod_moder': ('MikroClockRegistersH7', {8: 'rw', 9: 'rw'}),
    'gpiod_pupdr': ('MikroClockRegistersH7', {8: 'rw', 9: 'rw'}),
    'apcsdmmc_scb_ccr': (UNIT, {16: 'read'}),
}
ALIASES = {
    'sdmmc1en_rcc_ahb3enr_bit': ('rcc_ahb3enr', 16, 'clock'),
    'sdmmc1rst_bit': ('rcc_ahb3rstr', 16, 'rw'),
    'mode130_gpioc_moder_bit': ('gpioc_moder', 26, 'rw'),
    'mode131_gpioc_moder_bit': ('gpioc_moder', 27, 'rw'),
    'pupd130_gpioc_pupdr_bit': ('gpioc_pupdr', 26, 'rw'),
    'pupd131_gpioc_pupdr_bit': ('gpioc_pupdr', 27, 'rw'),
    'mode40_gpiod_moder_bit': ('gpiod_moder', 8, 'rw'),
    'mode41_gpiod_moder_bit': ('gpiod_moder', 9, 'rw'),
    'pupd40_gpiod_pupdr_bit': ('gpiod_pupdr', 8, 'rw'),
    'pupd41_gpiod_pupdr_bit': ('gpiod_pupdr', 9, 'rw'),
    'dc_bit': ('apcsdmmc_scb_ccr', 16, 'read'),
}
OWNED = frozenset(REGISTERS) | frozenset(ALIASES)


def render():
    return render_registers(UNIT, REGISTERS)
