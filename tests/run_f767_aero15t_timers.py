"""Execute the full archived timer unit with modeled TIM3 status flags."""

import json

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

import apc
from audit_aero15t_frontend import SNAPSHOT
from run_dma_config import write
from run_f767_goz_uart import build_machine, load, read_symbols, store
from run_f767_i2c2_runtime import call


WORK = apc.ROOT / 'build/f767-aero15t-timers'
NAME = 'Aero15tTimersProbe'
TIM2, TIM3 = 0x40000000, 0x40000400
SR = TIM3 + 0x10
CAPTURE_BITS = (2,4,8,16)
MASK = 0x1E5F
PROGRAM = f'program {NAME}; uses uTimers; begin TimersInit; while true do; end.'


def check(image, symbols):
    cpu = build_machine(image, symbols)
    store(cpu,TIM3+0x18,0x0C0C)
    store(cpu,TIM3+0x1C,0x0C0C)
    entry, = (value for name,value in symbols.items() if name.endswith('_$$_TIMERSINIT'))
    call(cpu,entry)
    expected = {0x40023840:3, TIM2:0x81, TIM2+0x28:107, TIM2+0x2C:5000,
                TIM3:0x81, TIM3+0x18:0x6C6C, TIM3+0x1C:0x6C6C,
                TIM3+0x20:0x1111, TIM3+0x28:9, TIM3+0x2C:10000,
                0x40020420:2, 0x40020820:0x22000000, 0x40020824:0x20,
                **{TIM3+offset:5000 for offset in (0x34,0x38,0x3C,0x40)}}
    actual = {address:load(cpu,address) for address in expected}
    assert actual == expected, actual
    pending = 0
    reads = 0
    writes = []

    def observe(machine, kind, address, width, value, _context):
        nonlocal pending, reads
        assert width == 4
        if kind == UC_MEM_READ:
            store(machine,address,pending)
            reads += 1
        else:
            writes.append(value)
            # Update flags can arrive after the read that found a capture.
            pending = (pending | 1) & value

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,observe,begin=SR,end=SR+3)
    for combination in range(16):
        pending = (combination << 1) | 0x40
        reads = 0
        writes.clear()
        call(cpu,symbols['APC_ISR_45'])
        assert reads == 4, (combination,reads)
        assert writes == [MASK & ~bit for bit in CAPTURE_BITS if (combination<<1) & bit], writes
        assert pending == (0x41 if combination else 0x40), (combination,pending)
    return {'registers':{hex(address):hex(value) for address,value in actual.items()},'statusCases':16}


def main():
    source = write(WORK/(NAME+'.mpas'),PROGRAM)
    unit = SNAPSHOT/'Timer/uTimers.mpas'
    report = {}
    for profile in ('debug','release'):
        out = WORK/profile
        result = apc.build(source,[unit],out,profile,target='STM32F767ZI',fixes=('aero15t-timers-init',),
                           libraries=('timer-registers-f767','pwm-goz-f767','nvic-f767'))
        report[profile] = check((out/(NAME+'.bin')).read_bytes(), read_symbols(out/(NAME+'.symbols.txt')))
        report[profile]['sha256'] = result['sha256']
        print(profile,'four PWM channels and 16 TIM3 IRQ scenarios',flush=True)
    (WORK/'machine.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
