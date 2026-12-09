"""Translate declared fixed-address registers to volatile FPC references."""


WIDTHS = {'byte': (1, 'Byte'), 'word': (2, 'Word'), 'dword': (4, 'LongWord')}
TARGETS = {'STM32F401CC', 'STM32F401RC', 'STM32F401RE'}
MMIO_START = 0x40000000
MMIO_END = 0x40030000


ARRAY_WINDOWS = {'STM32F767ZI': ((0x40013808,0x40013818),)}  # SYSCFG_EXTICR1..4


def address_value(token):
    text = token.text.lower()
    return int(text[1:], 16) if text.startswith('$') else int(text,16 if text.startswith('0x') else 10)


def array_declaration(tokens, keys, index, module, target, project, fail):
    from .capacities import CapacityConstants
    from .ram_scopes import ScalarScopes
    from .sbit_bindings import public_names

    close = index-4
    first = next((i for i in range(close-1, 2, -1) if keys[i] in ('[', ';')),None)
    if first is None or keys[first-2:first+1] != [':','array','[']:
        fail(close, 'Expected one fixed-address array of DWord registers')
    declaration = first-3
    scopes = ScalarScopes(module, {}, fail)
    bindings = scopes.names.get(keys[declaration], ())
    protected = {'dword', 'system'}
    if (len(bindings) != 1 or bindings[0].declaration != declaration or bindings[0].storage != 'module'
            or protected & scopes.names.keys() or module.name in protected):
        fail(declaration, 'Register arrays require an unshadowed module-level VAR declaration')
    for dependency, position in module.imports:
        units = [unit for unit in getattr(project,'modules',()) if unit.is_unit and unit.name == dependency]
        if len(units) != 1 or protected & public_names(units[0]):
            fail(position, 'Register arrays require unambiguous directly imported units')
    try:
        split = keys.index('..', first+1, close)
        constants = CapacityConstants(tokens)
        lower = constants.expression(first+1,split)
        upper = constants.expression(split+1,close)
        value = address_value(tokens[index+1])
    except ValueError:
        fail(index, 'Register arrays require static bounds and a literal MMIO address')
    size = 4*(upper-lower+1)
    if (size <= 0 or value % 4 or not any(
        start <= value and value+size <= end for start,end in ARRAY_WINDOWS.get(target, ())
    )):
        fail(index+1, 'Register array exceeds the supported contiguous DWord MMIO window')
    return first-1, f'array[{lower}..{upper}] of System.LongWord absolute ${value:08X};'


def lower_absolute_sfr(tokens, path, target, handled=(), *, project=None):
    from .callback_project import Module
    from .frontend import CompatibilityError

    def fail(i, reason):
        raise CompatibilityError(path, tokens[i], 'MP005', reason)

    keys = [token.text.lower() for token in tokens]
    edits, covered = [], set()
    for index, key in enumerate(keys):
        if key != 'absolute' or tokens[index].start in handled or index < 4 or index+6 >= len(tokens):
            continue
        if keys[index+2:index+7:2] != [';', ';', ';'] or set(keys[index+3:index+6:2]) != {'volatile', 'sfr'}:
            continue
        if keys[index-4:index] == [']','of','dword',';']:
            first, declaration = array_declaration(tokens, keys, index, Module(tokens,path), target, project, fail)
            edits.append((tokens[first].start,tokens[index+6].end,declaration))
            covered.update(token.start for token in tokens[index:index+7])
            continue
        name, tp, address = tokens[index-4], tokens[index-2], tokens[index+1]
        if (name.kind != 'id' or keys[index-3] != ':' or keys[index-1] != ';'
                or keys[index-5:index-4] not in (['var'], [';'])):
            raise CompatibilityError(path, name, 'MP005', 'Expected a single VAR register with a scalar type')
        if target is None or target.upper() not in TARGETS:
            raise CompatibilityError(path, address, 'MP005', 'Declared SFR placement requires an STM32F401 target')
        if tp.text.lower() not in WIDTHS:
            raise CompatibilityError(path, tp, 'MP005', 'Declared SFRs require Byte, Word or DWord')
        width, pascal_type = WIDTHS[tp.text.lower()]
        try:
            value = address_value(address)
        except ValueError:
            raise CompatibilityError(path, address, 'MP005', 'Declared SFRs require a literal MMIO address') from None
        ahb1_apb = MMIO_START <= value <= MMIO_END - width
        otg_fs = 0x50000000 <= value <= 0x50040000 - width
        if value % width or not (ahb1_apb or otg_fs):
            raise CompatibilityError(path, address, 'MP005', 'SFR address is misaligned or outside the supported F401 peripheral range')
        if otg_fs and width != 4:
            raise CompatibilityError(path, address, 'MP005', 'OTG FS registers require DWord accesses')
        # FPC 3.2.2 uses [vol_read, vol_write] when lowering a numeric absolute address.
        end = tokens[index+6]
        edits.append((tp.start, end.end, f'System.{pascal_type} absolute ${value:08X};'))
        covered.update(token.start for token in tokens[index:index+7])
    return edits, covered
