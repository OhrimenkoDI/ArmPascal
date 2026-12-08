"""Bounded scalar absolute storage in the F767 application DTCM window."""

from .callback_project import Module
from .scoped_aliases import declared_names


TARGET = 'STM32F767ZI'
WINDOW_START = 0x2000F000
WINDOW_END = 0x2000F0F0
SCALARS = {
    'byte': (1, 'Byte'),
    'word': (2, 'Word'),
    'dword': (4, 'LongWord'),
    'longword': (4, 'LongWord'),
    'integer': (2, 'SmallInt'),
    'longint': (4, 'LongInt'),
    'real': (4, 'Single'),
}


def bind_absolute_ram(tokens, path, target):
    from .frontend import CompatibilityError

    if target is None or target.upper() != TARGET:
        return {}, [], set()
    module = Module(tokens, path)
    keys = module.keys
    bindings, edits, covered = {}, [], set()

    def fail(i, message):
        raise CompatibilityError(path, tokens[i], 'MP006', message)

    declarations = declared_names(module)
    for i, key in enumerate(keys):
        if (key != 'absolute' or i < 5 or keys[i+2:i+3] != [';']
                or tokens[i+1].kind not in ('number', 'hex')
                or keys[i-3] != ':' or keys[i-1] != ';'
                or keys[i-5] not in ('var', ';') or keys[i-2] not in SCALARS):
            continue
        if keys[i+3:i+4] in (['volatile'], ['sfr'], ['far']):
            continue  # These qualifiers belong to the separate peripheral path.
        value = keys[i+1]
        try:
            address = int(value[1:], 16) if value.startswith('$') else int(value, 16 if value.startswith('0x') else 10)
        except ValueError:
            fail(i+1, 'Fixed DTCM storage requires a literal byte address')
        if not WINDOW_START <= address < WINDOW_END:
            continue
        width, pascal_type = SCALARS[keys[i-2]]
        start = i - 4
        if tokens[start].kind != 'id' or start not in declarations:
            fail(i, 'Fixed DTCM storage requires one scalar VAR declaration')
        boundary = module.boundary if not module.public(start) else 0
        section = next((token for token in reversed(keys[boundary:start])
                        if token in ('var', 'const', 'type', 'begin', 'end')), None)
        if section != 'var' or (not module.public(start) and
                any(k in ('procedure', 'function', 'operator', 'begin') for k in keys[boundary:start])):
            fail(i, 'Fixed DTCM storage requires module-level VAR storage')
        if address % width or address + width > WINDOW_END:
            fail(i+1, 'Fixed DTCM address is misaligned or exceeds the application window')
        if any(keys[n] in (keys[i-2], 'system') for n in declarations):
            fail(i, 'Fixed DTCM scalar type or System namespace is shadowed')
        name = keys[start].upper()
        if name in bindings:
            fail(start, 'Duplicate fixed DTCM scalar name')
        bindings[name] = (address, 0 if keys[i-2] == 'real' else width * 8)
        edits.append((tokens[i-2].start, tokens[i+2].end, f'System.{pascal_type} absolute ${address:08X};'))
        covered.add(tokens[i].start)
    return bindings, edits, covered
