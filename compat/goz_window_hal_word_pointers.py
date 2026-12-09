"""Preserve local word pointers derived from typed HAL peripheral bases."""

import hashlib

from .eth_mmio_f767 import MODULES, TARGET


FIX = 'goz-window-hal-word-pointers'
OWNER = 'hal_stm32f7xx'
SOURCE_SHA = MODULES[OWNER]
BASES = {
    'gpioxaddr': {0x20,0x24},
    'tim_base': {0,4,0xC,0x10,0x14,0x18,0x1C,0x20,0x28,0x2C,0x30,0x34,0x38,0x3C,0x40,0x44},
    'dma_stream_base': {0,4,8,0xC,0x14},
    'usart_base': {8,0xC,0x10,0x14},
    'spi_base': {0,4,0x10,0x1C},
}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def number(word):
    if word.startswith(('0x','$')):
        return int(word.removeprefix('0x').removeprefix('$'),16)
    return int(word)


def offset(words):
    if not words:
        return 0
    if len(words)==2 and words[0]=='+':
        return number(words[1])
    if len(words)==6 and words[0:2]==['+','('] and words[3]=='-' and words[-1]==')':
        return number(words[2])-number(words[4])
    raise ValueError('unsupported offset')


def addresses(tokens):
    keys = [t.text.lower() for t in tokens]
    if keys[:3] != ['unit',OWNER,';']:
        fail('requires the proven HAL_STM32F7xx module')
    implementation = keys.index('implementation')
    routines = [i for i in range(implementation,len(keys)) if keys[i] in ('procedure','function')]
    for start,stop in zip(routines,[*routines[1:],len(keys)]):
        border = next((i for i in range(start,stop) if keys[i]=='begin'),stop)
        formal = {keys[i] for i in range(start,border-3) if keys[i] in BASES
                  and keys[i+1:i+3]==[':','dword'] and keys[i+3] in (';',')')}
        pointers = {keys[i] for i in range(start,border-4) if keys[i+1:i+5]==[':','^','dword',';']}
        for i in range(border,stop-3):
            if keys[i] not in pointers or keys[i+1]!=':=' or keys[i+2] not in formal:
                continue
            end = keys.index(';',i+3,stop)
            try:
                delta = offset(keys[i+3:end])
            except ValueError:
                fail(f'cannot verify the address expression at line {tokens[i].line}')
            base = keys[i+2]
            if delta not in BASES[base]:
                fail(f'cannot verify the {base} offset at line {tokens[i].line}')
            yield tokens[i+2],tokens[end-1],base,delta


def lower(tokens):
    edits = []
    for first,last,_,_ in addresses(tokens):
        edits.extend(((first.start,first.start,'System.PLongWord('),(last.end,last.end,')')))
    if len(edits)!=108:
        fail('requires the 54 verified local pointer assignments')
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
            'behavior':'Retain typed word addressing for local GPIO, timer, DMA, USART and SPI pointers'}


def source_for_target(applied,target):
    source = next((row['source'] for row in applied if row['id'] == FIX),None)
    if source is not None and target != TARGET:
        fail(f'requires {TARGET}')
    return source
