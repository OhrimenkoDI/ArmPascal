"""Execute the unmodified Aero15t USART2 IRQ bodies against register cells."""

import json

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

import apc
from audit_aero15t_frontend import INCLUDES, SNAPSHOT
from run_aero15t_dtcm_profile import fixtures
from compat.goz_window_device_sfr import AERO_USART2_FIX
from compat.uart2_rx_dma_f767 import LINKED_LAYOUT, TARGET
from run_f767_goz_uart import build_machine, read_symbols, store
from run_f767_goz_window_legacy_math import write
from run_f767_i2c2_runtime import call


WORK = apc.ROOT / 'build/f767-aero15t-usart2-irq'
NAME = 'Aero15tUSART2IrqProbe'
ISR, ICR, RQR = 0x4000441C, 0x40004420, 0x40004418
HIFCR, NDTR = 0x4002600C, 0x4002608C
GPIO_ODR = 0x40020C14
TC, IDLE = 0x40, 0x10


def check(image, symbols):
    cpu = build_machine(image, symbols)
    marker, = (value for name, value in symbols.items() if name.endswith('_$$_USART2STRBUF'))
    actions = []

    def observe(_cpu, kind, address, width, value, _context):
        assert width == 4, (hex(address), width)
        actions.append(('read', address) if kind == UC_MEM_READ else ('write', address, value))

    for address in (ISR, ICR, RQR, HIFCR, NDTR, GPIO_ODR):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe, begin=address, end=address+3)
    uart = symbols['APC_ISR_54']
    for flags in (0, TC, IDLE, TC | IDLE):
        store(cpu, ISR, flags)
        store(cpu, ICR, 0xFFFFFFFF)
        store(cpu, RQR, 0xFFFFFFFF)
        store(cpu, NDTR, 100)
        store(cpu, GPIO_ODR, 0xA580)
        cpu.mem_write(marker, b'\xA5')
        actions.clear()
        call(cpu, uart)
        expected = [('read', ISR)]
        if flags & TC:
            expected.extend((('read', GPIO_ODR), ('write', GPIO_ODR, 0xA500), ('write', ICR, TC)))
        expected.append(('read', ISR))
        if flags & IDLE:
            expected.extend((('read', NDTR), ('write', ICR, IDLE), ('write', RQR, 8)))
        assert actions == expected, (hex(flags), actions, expected)
        assert cpu.mem_read(marker, 1)[0] == (28 if flags & IDLE else 0xA5)
    actions.clear()
    call(cpu, symbols['APC_ISR_33'])
    assert actions == [('write', HIFCR, 1 << 21)], actions


def main():
    _, storage, _, _, _ = fixtures()
    source = write(WORK / (NAME + '.mpas'),
                   f'program {NAME}; uses uUSART2DMA,uMainVar;\n'
                   'begin USART2DMAinit; while true do; end.\n')
    # The archived USART2 unit imports uCRC32 without referencing any symbol from it.
    inert_import = write(WORK / 'uCRC32.mpas', 'unit uCRC32; implementation end.\n')
    unit = SNAPSHOT / 'UART/uUSART2DMA.mpas'
    report = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        result = apc.build(source, [unit, inert_import, *storage], out, profile,
                           include_dirs=(INCLUDES,), fixes=(AERO_USART2_FIX,), target=TARGET,
                           libraries=('gpio-f767', 'nvic-f767', 'uart-f767', 'uart2-rx-dma-f767'),
                           dtcm_layout=LINKED_LAYOUT)
        check((out / (NAME + '.bin')).read_bytes(), read_symbols(out / (NAME + '.symbols.txt')))
        report[profile] = {'uartFlagCases': 4, 'dmaFlagCases': 1, 'sha256': result['sha256']}
        print(profile, 'Aero15t USART2 flags and DMA1 Stream 6 commands match', flush=True)
    (WORK / 'machine.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
