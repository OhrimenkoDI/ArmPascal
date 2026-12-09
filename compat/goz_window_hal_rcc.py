"""Bind only the audited RCC uses of the preserved GOZ-Window HAL."""

import hashlib

from .eth_mmio_f767 import MODULES, TARGET


FIX = 'goz-window-hal-rcc'
UNIT = 'APCGozWindowRCC'
OWNER = 'hal_stm32f7xx'
SOURCE_SHA = MODULES[OWNER]
ENABLE_REGISTERS = {'ahb1':0x40023830, 'ahb2':0x40023834, 'ahb3':0x40023838,
                    'apb1':0x40023840, 'apb2':0x40023844}
CONFIG_REGISTER = 0x40023808
FIELDS = {**{f'gpio{letter}en':('ahb1',i) for i,letter in enumerate('abcdefg')},
          'ethmacen':('ahb1',25),'ethmactxen':('ahb1',26),'ethmacrxen':('ahb1',27),
          'syscfgen':('apb2',14)}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def lower(tokens):
    keys = [token.text.lower() for token in tokens]
    if keys[:3] != ['unit',OWNER,';']:
        fail('requires the proven HAL_STM32F7xx unit')
    edits = []
    used_registers = set()

    def edit(pattern, replacement, expected=1):
        clause = pattern.split()
        found = [i for i,k in enumerate(keys) if k == clause[0] and keys[i:i+len(clause)] == clause]
        if len(found) != expected:
            fail(f'requires {expected} original occurrence(s) of {pattern}')
        for first in found:
            last = first + len(clause)
            edits.append((tokens[first].start,tokens[last-1].end,replacement))
            used_registers.update(i for i in range(first,last) if keys[i] in registers)

    registers = {'rcc_cfgr',*(f'rcc_{bus}enr' for bus in ENABLE_REGISTERS)}
    for bit_name,(bus,bit) in FIELDS.items():
        register = f'rcc_{bus}enr'
        address = ENABLE_REGISTERS[bus]
        edit(f'{register} . {bit_name} := 1 ; nop ;',
             f'{UNIT}.EnableClock(\u0024{address:08X}, \u0024{1<<bit:08X});')
    edit('modify_reg ( rcc_cfgr ,',f'{UNIT}.UpdateClockRegister(\u0024{CONFIG_REGISTER:08X},',2)
    for bus,address in ENABLE_REGISTERS.items():
        register = f'rcc_{bus}enr'
        mask = f'RCC_{bus.upper()}Periph'
        edit(f'{register} := {register} or {mask.lower()} ;',f'{UNIT}.UpdateClockRegister(\u0024{address:08X}, 0, {mask});')
        edit(f'{register} := {register} and not ( {mask.lower()} ) ;',f'{UNIT}.UpdateClockRegister(\u0024{address:08X}, {mask}, 0);')
    edit('clearmsk , setmask','ClearMask, SetMask')
    if used_registers != {i for i,k in enumerate(keys) if k in registers}:
        fail('found a use outside the verified RCC statements')
    return edits


def plan(inputs,texts):
    matches = [(path,text) for path,text in zip(inputs,texts)
               if hashlib.sha256(path.read_bytes()).hexdigest() == SOURCE_SHA]
    if len(matches) != 1 or matches[0][0].read_bytes().decode('cp1251') != matches[0][1]:
        fail('requires one unchanged HAL_STM32F7xx, SHA-256 '+SOURCE_SHA)
    path, source = matches[0]
    from .frontend import tokenize
    lower([t for t in tokenize(source) if t.kind not in ('comment','space')])
    return {'id':FIX,'version':1,'stage':'frontend','source':str(path),'sha256':SOURCE_SHA,
            'behavior':'Preserve the audited RCC word read-modify-write operations and their NOPs'}


def source_for_target(applied,target):
    source = next((row['source'] for row in applied if row['id'] == FIX),None)
    if source is not None and target != TARGET:
        fail(f'requires {TARGET}')
    return source
