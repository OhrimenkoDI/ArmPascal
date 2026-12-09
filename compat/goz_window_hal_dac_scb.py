"""Bind two measured device registers and the HAL's six-instruction delay."""

import hashlib

from .eth_mmio_f767 import MODULES, TARGET


FIX='goz-window-hal-dac-scb'
OWNER='hal_stm32f7xx'
SOURCE_SHA=MODULES[OWNER]
REGISTERS={'dac_cr':(0x40007400,10),'scb_ccr':(0xE000ED14,8)}
DELAY='procedure __schedule_barrier ( ) ; begin nop ; nop ; nop ; nop ; nop ; nop ; end ;'.split()


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def lower(tokens):
    keys=[token.text.lower() for token in tokens]
    if keys[:3]!=['unit',OWNER,';']:
        fail('requires the proven HAL_STM32F7xx module')
    implementation=keys.index('implementation')
    edits=[]
    for name,(address,count) in REGISTERS.items():
        indices=[i for i,k in enumerate(keys) if k==name]
        if len(indices)!=count or any(i<=implementation or keys[i-1] in ('@','.', '^') for i in indices):
            fail(f'requires the original {name.upper()} read and write sites')
        edits.extend((tokens[i].start,tokens[i].end,f'System.PLongWord(\u0024{address:08X})^') for i in indices)
    blocks=[i for i,k in enumerate(keys) if k=='procedure' and keys[i:i+len(DELAY)]==DELAY]
    if len(blocks)!=1:
        fail('requires the exact six-NOP __schedule_barrier')
    start,=blocks
    nops={tokens[start+i].start for i,k in enumerate(DELAY) if k=='nop'}
    edits.extend((tokens[start+i].start,tokens[start+i].end,'asm nop end') for i,k in enumerate(DELAY) if k=='nop')
    return edits,nops


def plan(inputs,texts):
    matches=[(path,text) for path,text in zip(inputs,texts) if hashlib.sha256(path.read_bytes()).hexdigest()==SOURCE_SHA]
    if len(matches)!=1 or matches[0][0].read_bytes().decode('cp1251')!=matches[0][1]:
        fail('requires one unchanged HAL_STM32F7xx, SHA-256 '+SOURCE_SHA)
    path,source=matches[0]
    from .frontend import tokenize
    lower([t for t in tokenize(source) if t.kind not in ('comment','space')])
    return {'id':FIX,'version':1,'stage':'frontend','source':str(path),'sha256':SOURCE_SHA,
            'behavior':'Retain DAC_CR and SCB_CCR word accesses and six NOPs in the pinned delay'}


def source_for_target(applied,target):
    source=next((row['source'] for row in applied if row['id']==FIX),None)
    if source is not None and target!=TARGET:
        fail(f'requires {TARGET}')
    return source
