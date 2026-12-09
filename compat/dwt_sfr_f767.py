"""Pinned GOZ-Window declarations for three STM32F767ZI core registers."""

FIX = 'goz-window-dwt'
TARGET = 'STM32F767ZI'
REGISTERS = (
    ('dwt_ctrl',0xE0001000,False),
    ('dwt_cycnt',0xE0001004,False),
    ('demcr',0xE000EDFC,True),
)


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def declarations(keys):
    if keys[:4] != ['unit','hal_stm32f7xx',';','var'] or 'implementation' not in keys:
        fail('requires the proven HAL_STM32F7xx interface')
    start = 4
    result = []
    for name,address,far in REGISTERS:
        expected = [name,':','dword',';','absolute',f'0x{address:08x}',';','volatile',';','sfr',';']
        if far:
            expected.extend(('far',';'))
        stop = start+len(expected)
        if keys[start:stop] != expected:
            fail(f'requires the DWord declaration of {name.upper()} at ${address:08X}')
        result.append((start,stop,address))
        start = stop
    return result


def verify_project(inputs, source_texts, applied, target):
    selected = next((row for row in applied if row['id'] == FIX),None)
    if selected is None:
        return None
    if target != TARGET:
        fail(f'requires {TARGET}')

    from .frontend import tokenize
    names = {name for name,_,_ in REGISTERS}
    for path,text in zip(inputs,source_texts):
        keys = [token.text.lower() for token in tokenize(text,str(path)) if token.kind not in ('comment','space')]
        if str(path) == selected['source']:
            declarations(keys)
        elif not names.isdisjoint(keys):
            fail(f'cannot authorize direct DWT register aliases outside HAL_STM32F7xx in {path}')
    return selected['source']


def lower(tokens, selected, target):
    if not selected:
        return [], set()
    if target != TARGET:
        fail(f'requires {TARGET}')
    keys = [token.text.lower() for token in tokens]
    placements = declarations(keys)
    implementation = tokens[keys.index('implementation')]
    edits = [(implementation.start,implementation.start,'{$OPTIMIZATION NOCSE} ')]
    allowed = set()
    for first,last,address in placements:
        start,stop = tokens[first+2],tokens[last-1]
        edits.append((start.start,stop.end,f'System.LongWord absolute ${address:08X};'))
        allowed.update(token.start for token in tokens[first+3:last])
    return edits, allowed
