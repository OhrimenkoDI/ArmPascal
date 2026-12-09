"""Execute the full archived SPI unit against memory-mapped test cells."""

import json
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

import apc
from audit_aero15t_frontend import SNAPSHOT
from compat.f767_spi_dma import FIX, M0AR, REGISTERS, TARGET
from run_dma_config import write
from run_f767_goz_uart import build_machine, load, read_symbols, store
from run_f767_i2c2_runtime import call


WORK = apc.ROOT / 'build/f767-aero15t-spi'
NAME = 'Aero15tSpiProbe'
EXTI_PR = 0x40013C14
PIN_STATE = {0x40020000: 0x80000000, 0x40020024: 0x60000000,
             0x40020420: 0x00060700, 0x40020824: 0x00000600}
PERIPHERAL_STATE = {0x40023840: 0x8000, 0x40023844: 0x4000,
                    0x40013C00: 0x8000, 0x40013C08: 0x8000, 0x40013C0C: 0x2000,
                    0x40003C00: 0x40, 0x40003C04: 0x1701}


def check(image, symbols):
    cpu = build_machine(image, symbols)
    store(cpu, 0x40013C0C, 0xA000)
    store(cpu, 0x40013814, 0xFFFF)
    init, = (value for name,value in symbols.items() if name.endswith('_$$_SPIINIT'))
    call(cpu, init)
    expected = PIN_STATE | PERIPHERAL_STATE | {0x40013814: 0x0FFF}
    actual = {address:load(cpu,address) for address in expected}
    assert actual == expected, actual
    buffer = load(cpu, REGISTERS[M0AR])
    assert buffer == symbols['U_$USPI_$$_SPI3RESIVEBUF']
    sample = b''.join(struct.pack('<I', 0x12345670+i) for i in range(9))
    cpu.mem_write(buffer, sample)
    output = symbols['U_$USPI_$$_INTRESIVESSI']
    irq = symbols['APC_ISR_56']
    events = []
    def observe(machine, kind, address, width, value, _context):
        assert width == 4, (hex(address), width)
        events.append(('read', load(machine,address)) if kind == UC_MEM_READ else ('write',value))
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe, begin=EXTI_PR, end=EXTI_PR+3)
    store(cpu, EXTI_PR, 0x4000)
    call(cpu, irq)
    assert events == [('read',0x4000)] and bytes(cpu.mem_read(output,36)) == bytes(36), events
    events.clear()
    store(cpu, EXTI_PR, 0xC000)
    call(cpu, irq)
    assert events == [('read',0xC000),('write',0x8000)], events
    assert bytes(cpu.mem_read(output,36)) == sample
    return {'registers':{hex(address):hex(value) for address,value in actual.items()},
            'pendingTrace':events, 'receivedBytes':len(sample)}


def main():
    source = write(WORK/(NAME+'.mpas'), f'program {NAME}; uses uSPI; begin SPIInit; while true do; end.\n')
    # The SPI archive uses only the LED bit from the application unit.
    fixture = write(WORK/'uPerf.mpas', 'unit uPerf; var LEDR0: sbit at GPIOB_ODR.14; implementation end.\n')
    unit = SNAPSHOT/'SPI/uSPI.mpas'
    report = {}
    for profile in ('debug', 'release'):
        out = WORK/profile
        result = apc.build(source,[unit,fixture],out,profile,target=TARGET,fixes=(FIX,),
                           libraries=('gpio-f767','nvic-f767','pwm-goz-f767'))
        report[profile] = check((out/(NAME+'.bin')).read_bytes(), read_symbols(out/(NAME+'.symbols.txt')))
        report[profile]['sha256'] = result['sha256']
        print(profile, 'SPI3 pin selection, EXTI15 W1C and 36 received bytes',flush=True)
    (WORK/'machine.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
