"""STM32H743 bank 2 Flash register bindings, without device initialization."""
from .callback_project import Module
from .capacities import CapacityConstants
from .const_pointers import enum_declarations
from .h7_uart_dma_registers import render as render_registers
from .sbit_bindings import public_names
from .scoped_aliases import declared_names


LIBRARY = 'flash-registers-h743'
UNIT = 'MikroFlashRegistersH743'
REGISTERS = {'flash_keyr2':0x52002104, 'flash_cr2':0x5200210C,
             'flash_sr2':0x52002110, 'flash_ccr2':0x52002114}
CLEARABLE = 0x1FEF0000
ALIASES = {
    'qw2_bit': ('flash_sr2', 2, 'read'),
    'lock2_bit': ('flash_cr2', 0, 'set-only'),
    'pg2_bit': ('flash_cr2', 1, 'rw'),
    'ser2_bit': ('flash_cr2', 2, 'rw'),
    'start2_bit': ('flash_cr2', 7, 'trigger'),
    **{f'snb2{i}_bit': ('flash_cr2', 8+i, 'rw') for i in range(3)},
}
BIT_REGISTERS = {name:(UNIT, {}) for name in ('flash_cr2','flash_sr2')}
OWNED = frozenset(REGISTERS) | frozenset(ALIASES)


def render():
    return render_registers(UNIT, REGISTERS)


def literal(module, pos, constants, enums):
    keys, tokens = module.keys, module.tokens
    if tokens[pos].kind == 'id':
        name = keys[pos]
        definitions = constants.definitions.get(name, ())
        if (len(definitions) != 1 or name in constants.shadowed or name in enums
                or definitions[0][0] >= pos or definitions[0][1] is None):
            return None
        pos, stop = definitions[0][1]
        if stop != pos+1:
            return None
    if tokens[pos].kind == 'hex':
        digits = keys[pos][1:] if keys[pos].startswith('$') else keys[pos][2:]
        if 1 <= len(digits) <= 8:
            return int(digits,16)
    if tokens[pos].kind == 'number' and len(keys[pos]) <= 10 and keys[pos].isdecimal():
        return int(keys[pos])
    return None


def lower(tokens, path, project):
    from .frontend import CompatibilityError

    keys = [t.text.lower() for t in tokens]
    hits = [i for i,k in enumerate(keys) if k in OWNED]
    if not hits:
        return []
    module = Module(tokens,path)
    enums = {keys[i] for i in enum_declarations(module)}
    protected = {'system','mikrocompat',UNIT.lower()}
    names = {keys[i] for i in declared_names(module)} | enums | {module.name}

    def fail(i, msg):
        raise CompatibilityError(path, tokens[i], 'MP024', msg)

    if protected & names:
        fail(hits[0], 'Flash register support requires unshadowed runtime units')
    for dependency, _ in module.imports:
        matches = [m for m in getattr(project,'modules',()) if m.is_unit and m.name == dependency]
        if len(matches) != 1 or (OWNED | protected) & public_names(matches[0]):
            fail(hits[0], 'Flash register support requires unambiguous direct imports')
    constants = CapacityConstants(tokens)
    edits = []
    for i in hits:
        key = keys[i]
        if key in ALIASES:
            continue  # Checked by SBitBinding, including read and write policies.
        word = f'{UNIT}.{key.upper()}'
        before = keys[i-1] if i else ''
        after = keys[i+1:i+2]
        if key == 'flash_sr2':
            if not ((before == ':=' and after in ([';'], ['end'], ['else']))
                    or (before in ('(',':=') and after == ['and'])):
                fail(i, 'FLASH_SR2 requires a direct or masked read')
            edits.append((tokens[i].start,tokens[i].end,f'MikroCompat.__APCVolatileLoad32(@{word})'))
        elif key in ('flash_ccr2','flash_keyr2'):
            if (before not in ('begin',';','then','else','do','repeat',':') or after != [':=']
                    or i+3 >= len(keys) or keys[i+3] not in (';','end','else')):
                fail(i, 'Write-only register requires a direct word assignment')
            value = literal(module,i+2,constants,enums)
            if value is None or value > 0xffffffff:
                fail(i, 'Expected one unsigned 32-bit literal or module constant')
            if key == 'flash_ccr2' and value & ~CLEARABLE:
                fail(i, 'FLASH_CCR2 mask includes reserved bits')
            edits.extend(((tokens[i].start,tokens[i].end,f'MikroCompat.__APCVolatileStore32(@{word}'),
                          (tokens[i+1].start,tokens[i+1].end,','),
                          (tokens[i+2].end,tokens[i+2].end,')')))
        else:
            fail(i, 'Direct FLASH_CR2 access requires a checked bit alias')
    return edits
