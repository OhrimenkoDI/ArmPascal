"""STM32H743 CPU1 EXTI GPIO lines and their checked bit access."""

from .h7_uart_dma_registers import render as render_registers


LIBRARY = 'exti-registers-h743'
UNIT = 'MikroEXTIRegistersH743'
REGISTERS = {
    'exti_rtsr1': 0x58000000,
    'exti_ftsr1': 0x58000004,
    'exti_swier1': 0x58000008,
    'exti_cpuimr1': 0x58000080,
    'exti_cpupr1': 0x58000088,
    **{f'syscfg_exticr{index}': 0x58000404 + index * 4 for index in range(1, 5)},
}
BIT_REGISTERS = {
    'exti_cpupr1': (UNIT, dict.fromkeys(range(16), 'w1c')),
    'rcc_apb4enr': ('MikroClockRegistersH7', {1: 'clock'}),
}
ALIASES = {f'pr{line}_bit': ('exti_cpupr1', line, 'w1c') for line in range(16)}
ALIASES['syscfgen_bit'] = ('rcc_apb4enr', 1, 'clock')
OWNED = frozenset(REGISTERS) | frozenset(ALIASES)


def render():
    return render_registers(UNIT, REGISTERS)
