"""Execute the original UART5 and DMA1 IRQ bodies against register cells."""

import json
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

import apc
from audit_aero15t_frontend import SNAPSHOT
from compat.goz_window_device_sfr import AERO_UART5_ROLE
from compat.project import read_source
from run_f767_goz_uart import build_machine, read_symbols, store
from run_f767_goz_window_legacy_math import write
from run_f767_i2c2_runtime import call


WORK = apc.ROOT / 'build/f767-aero15t-uart5-irq'
NAME = 'Aero15tUART5IrqProbe'
ISR, ICR, RQR = 0x4000501C, 0x40005020, 0x40005018
HIFCR, NDTR = 0x4002600C, 0x40026014
TC, IDLE = 0x40, 0x10


def fixture():
    source,_ = read_source(SNAPSHOT/'UART/uUART5DMA.mpas')
    start = source.index('Const')
    stop = source.index('Procedure UART5DMAinit;')
    impl = source.index('implementation',stop)
    end = source.index('Procedure UART5DMAinit;',impl)
    return 'unit uUART5DMA;\n'+source[start:stop]+source[impl:end]+'end.\n'


def check(image,symbols):
    cpu = build_machine(image,symbols)
    marker, = (value for name,value in symbols.items() if name.endswith('_$$_UART5STRBUF'))
    actions = []
    def observe(machine,kind,address,width,value,_):
        assert width==4
        if kind==UC_MEM_READ:
            actions.append(('read',address))
        else:
            actions.append(('write',address,value))
    for address in (ISR,ICR,RQR,HIFCR,NDTR):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,observe,begin=address,end=address+3)
    uart = symbols['APC_ISR_69']
    for flags in (0,TC,IDLE,TC|IDLE):
        store(cpu,ISR,flags)
        store(cpu,ICR,0xFFFFFFFF)
        store(cpu,RQR,0xFFFFFFFF)
        store(cpu,NDTR,100)
        cpu.mem_write(marker,b'\xA5')
        actions.clear()
        call(cpu,uart)
        expected = [('read',ISR)]
        if flags & TC:
            expected.append(('write',ICR,TC))
        expected.append(('read',ISR))
        if flags & IDLE:
            expected.extend((('read',NDTR),('write',ICR,IDLE),('write',RQR,8)))
        assert actions==expected, (flags,actions)
        assert cpu.mem_read(marker,1)[0] == (28 if flags & IDLE else 0xA5)
    actions.clear()
    call(cpu,symbols['APC_ISR_63'])
    assert actions == [('write',HIFCR,0x08000000)], actions


def main():
    source = write(WORK/(NAME+'.mpas'),f'program {NAME}; uses uUART5DMA; begin while true do; end.\n')
    unit = write(WORK/'uUART5DMA.mpas',fixture())
    report = {}
    for profile in ('debug','release'):
        out = WORK/profile
        with patch('compat.goz_window_device_sfr.roles_for_target',return_value={str(unit):AERO_UART5_ROLE}):
            result = apc.build(source,[unit],out,profile,target='STM32F767ZI',libraries=('gpio-f767',))
        check((out/(NAME+'.bin')).read_bytes(),read_symbols(out/(NAME+'.symbols.txt')))
        report[profile] = {'uartFlagCases':4,'dmaFlagCases':1,'sha256':result['sha256']}
        print(profile,'four UART5 flag cases and DMA1 Stream 7 W1C',flush=True)
    (WORK/'machine.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
