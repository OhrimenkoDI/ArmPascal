"""Selected device constants and verified 32-bit Flash controller SFRs."""

import json
from pathlib import Path

from .absolute_sfr import TARGETS as F401_TARGETS


F401_FLASH_REGISTERS = ('FLASH_KEYR', 'FLASH_SR', 'FLASH_CR')


def uses_device_memory(tokens, target):
    names = {t.text.upper() for t in tokens if t.kind == 'id'}
    return '__FLASH_SIZE' in names or (
        target is not None and target.upper() in F401_TARGETS and
        not names.isdisjoint(F401_FLASH_REGISTERS)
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
    lines.extend(('implementation', 'end.', ''))
    return '\r\n'.join(lines).encode('ascii')
