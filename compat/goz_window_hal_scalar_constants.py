"""Preserve typed scalar dependencies in the pinned GOZ-Window HAL."""

import hashlib

from .eth_mmio_f767 import MODULES, TARGET


FIX = 'goz-window-hal-scalar-constants'
OWNER = 'hal_stm32f7xx'
SOURCE_SHA = MODULES[OWNER]
CASTS = {'dword':'System.LongWord', 'word':'System.Word', 'byte':'System.Byte'}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def declarations(tokens):
    keys = [token.text.lower() for token in tokens]
    if keys[:3] != ['unit',OWNER,';']:
        fail('requires the proven HAL_STM32F7xx module')
    first = keys.index('const')+1
    last = keys.index('type',first)
    rows, seen = [], set()
    start = first
    while start < last:
        stop = keys.index(';',start,last)
        equal = keys.index('=',start,stop)
        name = keys[start]
        if name in seen or equal not in (start+1,start+3):
            fail(f'cannot verify the declaration of {name}')
        kind = keys[start+2] if equal == start+3 else None
        if kind is not None and (keys[start+1] != ':' or kind not in (*CASTS,'boolean')):
            fail(f'cannot verify the scalar type of {name}')
        expression = tokens[equal+1:stop]
        words = keys[equal+1:stop]
        allowed = ('(',')','+','shl','or','false','true','ivt_int_otg_fs')
        if not expression or any(t.kind not in ('number','hex') and k not in seen and k not in allowed
                                 for k,t in zip(words,expression)):
            fail(f'cannot verify the scalar initializer of {name}')
        rows.append((tokens[start],kind,tokens[start+1:equal],expression))
        seen.add(name)
        start = stop+1
    return rows


def lower(tokens):
    rows = declarations(tokens)
    references = {token.text.lower() for _,_,_,rhs in rows for token in rhs if token.kind == 'id'}
    rebound = {name.text.lower() for name,kind,_,_ in rows if name.text.lower() in references and kind in CASTS}
    if any(t.text.lower() in rebound and tokens[i-1].text == '@' for i,t in enumerate(tokens) if i):
        fail('requires value-only references to the original typed constants')
    edits = []
    for name,kind,annotation,rhs in rows:
        if name.text.lower() not in rebound:
            continue
        edits.extend(((annotation[0].start, annotation[-1].end, ''),
                      (rhs[0].start, rhs[0].start, CASTS[kind]+'('),
                      (rhs[-1].end, rhs[-1].end, ')')))
    return edits,rebound


def plan(inputs,texts):
    matches = [(path, text) for path,text in zip(inputs,texts) if hashlib.sha256(path.read_bytes()).hexdigest() == SOURCE_SHA]
    if len(matches) != 1 or matches[0][0].read_bytes().decode('cp1251') != matches[0][1]:
        fail('requires one unchanged HAL_STM32F7xx, SHA-256 '+SOURCE_SHA)
    path, source = matches[0]
    from .frontend import tokenize
    tokens = [token for token in tokenize(source) if token.kind not in ('comment','space')]
    _,rebound = lower(tokens)
    return {'id':FIX,'version':1,'stage':'frontend','source':str(path),
                    'sha256':SOURCE_SHA,'constantCount':len(rebound),
                    'behavior':'Retain Word and DWord values while allowing their use in scalar initializers'}


def source_for_target(applied,target):
    source = next((row['source'] for row in applied if row['id'] == FIX),None)
    if source is not None and target != TARGET:
        fail(f'requires {TARGET}')
    return source
