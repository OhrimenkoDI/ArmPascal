"""Direction-checked SCB cache register references in the pinned F767 HAL."""
from .dwt_sfr_f767 import TARGET


FIX = 'goz-window-scb-cache-sfr'
REGISTERS = (
    ('scb_ccsidr',0xE000ED80,'r'),
    ('scb_csselr',0xE000ED84,'rw'),
    ('scb_iciallu',0xE000EF50,'w'),
    ('scb_reserved',0xE000EF54,''),
    ('scb_icimvau',0xE000EF58,''),
    ('scb_dcimvac',0xE000EF5C,''),
    ('scb_dcisw',0xE000EF60,'w'),
    ('scb_dccmvau',0xE000EF64,''),
    ('scb_dccmvac',0xE000EF68,''),
    ('scb_dccimvac',0xE000EF70,''),
    ('scb_dccisw',0xE000EF74,'w'),
    ('scb_bpiall',0xE000EF78,''),
)
CACHE_ROUTINES = {
    'scb_enableicache','scb_disableicache','scb_enabledcache','scb_disabledcache',
}
STATEMENT_START = {'begin',';','then','else','do','repeat'}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def declarations(keys):
    if keys[:3] != ['unit','hal_stm32f7xx',';'] or 'implementation' not in keys:
        fail('requires the proven HAL_STM32F7xx interface')
    first = next((i for i in range(3,len(keys)) if keys[i] == REGISTERS[0][0]),None)
    if first is None or keys[first-1] != 'var':
        fail('requires the module-level SCB cache register declarations')
    start = first
    result = []
    for name,address,direction in REGISTERS:
        expected = [name,':','dword',';','absolute',f'0x{address:08x}',';','volatile',';','sfr',';','far',';']
        stop = start+len(expected)
        if keys[start:stop] != expected:
            fail(f'requires the DWord declaration of {name.upper()} at ${address:08X}')
        result.append((start,stop,address,direction))
        start = stop
    return result


def checked_uses(keys, placements):
    names = {name:direction for name,_,direction in REGISTERS}
    definitions = {first for first,_,_,_ in placements}
    mask_positions = []
    for i,name in enumerate(keys):
        if name not in names or i in definitions:
            continue
        access = names[name]
        if not access:
            fail(f'cannot use the unbound {name.upper()} declaration')
        previous = keys[i-1]
        if previous in ('@','.','^'):
            fail(f'cannot expose or qualify the address of {name.upper()}')
        if name == 'scb_csselr' and keys[i+1:i+6] == ['.','b1',':=','0',';'] and previous in STATEMENT_START:
            mask_positions.append(i)
        elif keys[i+1:i+2] == [':='] and previous in STATEMENT_START:
            if 'w' not in access:
                fail(f'{name.upper()} is read-only')
        elif previous == ':=' and keys[i+1:i+2] == [';']:
            if 'r' not in access:
                fail(f'{name.upper()} is write-only')
        else:
            fail(f'unsupported use of {name.upper()}')
    return mask_positions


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
        local = str(path) == selected['source']
        if local:
            checked_uses(keys,declarations(keys))
        elif not names.isdisjoint(keys):
            fail(f'cannot authorize direct SCB cache register aliases outside HAL_STM32F7xx in {path}')
        for i,key in enumerate(keys):
            if key in CACHE_ROUTINES and not (local and keys[i-1] == 'procedure'):
                fail(f'{key} requires a separately verified cache sequence in {path}')
    return selected['source']


def lower(tokens, selected, target):
    if not selected:
        return [], set(), set()
    if target != TARGET:
        fail(f'requires {TARGET}')
    keys = [token.text.lower() for token in tokens]
    placements = declarations(keys)
    edits, allowed, members = [], set(), set()
    for first,last,address,direction in placements:
        stop = tokens[last-1]
        if direction:
            edits.append((tokens[first+2].start,stop.end,f'System.LongWord absolute ${address:08X};'))
        else:
            edits.append((tokens[first].start,stop.end,''))
        allowed.update(token.start for token in tokens[first+3:last])
    for i in checked_uses(keys,placements):
        name = tokens[i].text
        edits.append((tokens[i].start,tokens[i+4].end,f'{name} := {name} and System.LongWord($FFFFFFFD)'))
        members.add(tokens[i+2].start)
    return edits, allowed, members
