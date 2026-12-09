"""Selected device constants and verified 32-bit register access."""

import json
from pathlib import Path

from .absolute_sfr import TARGETS as F401_TARGETS


F401_FLASH_REGISTERS = ('FLASH_KEYR', 'FLASH_SR', 'FLASH_CR')
F767_TIMER_TARGET = 'STM32F767ZI'
F767_TIMER_COUNTER_ENABLE = {
    'cen_tim2_cr1_bit': (2, 0x40000000),
    'cen_tim3_cr1_bit': (3, 0x40000400),
    'cen_tim5_cr1_bit': (5, 0x40000C00),
}


def timer_counter_enable_read(name):
    timer, _ = F767_TIMER_COUNTER_ENABLE[name]
    return f'APCDeviceMemory.APCF767Timer{timer}CounterEnabled()'


def timer_counter_enable_write(name, value):
    timer, _ = F767_TIMER_COUNTER_ENABLE[name]
    return f'APCDeviceMemory.APCF767SetTimer{timer}CounterEnabled({value})'


F767_TIMER_CONTROL = {f'tim{timer}_cr1': name
                      for name, (timer, _) in F767_TIMER_COUNTER_ENABLE.items()}


def timer_counter_selectors(tokens):
    keys = [token.text.casefold() for token in tokens]
    return {i: F767_TIMER_CONTROL[key] for i,key in enumerate(keys[:-2])
            if key in F767_TIMER_CONTROL and keys[i+1:i+3]==['.', 'cen']}


def uses_device_memory(tokens, target):
    names = {t.text.upper() for t in tokens if t.kind == 'id'}
    return '__FLASH_SIZE' in names or (
        target is not None and target.upper() in F401_TARGETS and
        not names.isdisjoint(F401_FLASH_REGISTERS)
    ) or (
        target is not None and target.upper()==F767_TIMER_TARGET and
        (any(name.upper() in names for name in F767_TIMER_COUNTER_ENABLE) or bool(timer_counter_selectors(tokens)))
    )


def f401_sfr(target):
    spec = json.loads((Path(__file__).parent / 'data/f401-sfr.json').read_bytes())
    return spec['common'] | spec['xe' if target == 'STM32F401RE' else 'xc']


def render_device_memory(target, sfr):
    lines = [
        'unit APCDeviceMemory;',
        '{$mode objfpc}',
        'interface',
        f'const __FLASH_SIZE = System.LongWord(${target.flash_bytes:08X});',
    ]
    if target.name in F401_TARGETS:
        lines.append('var')
        for name in F401_FLASH_REGISTERS:
            address, width = sfr[name]
            if width != 4:
                raise ValueError(f'Expected a 32-bit F401 register: {name}')
            lines.append(f'  {name}: System.LongWord absolute ${address:08X};')
    if target.name == F767_TIMER_TARGET:
        timers = F767_TIMER_COUNTER_ENABLE.values()
        for timer, _ in timers:
            lines.append(f'function APCF767Timer{timer}CounterEnabled: System.LongWord;')
            lines.append(f'procedure APCF767SetTimer{timer}CounterEnabled(Enabled: System.LongWord);')
        lines.extend(('implementation', 'var'))
        for timer, address in timers:
            lines.append(f'  Timer{timer}Control: System.LongWord absolute ${address:08X};')
        # The pinned ARM backend treats numeric absolute register accesses as volatile.
        for timer, _ in timers:
            lines.extend((f'function APCF767Timer{timer}CounterEnabled: System.LongWord;',
                          f'begin Result := Timer{timer}Control and 1; end;',
                          f'procedure APCF767SetTimer{timer}CounterEnabled(Enabled: System.LongWord);',
                          f'begin Timer{timer}Control := (Timer{timer}Control and not System.LongWord(1)) or (Enabled and 1); end;'))
    else:
        lines.append('implementation')
    lines.extend(('end.', ''))
    return '\r\n'.join(lines).encode('ascii')
