"""Read the H7 GPIO input registers as separate volatile words."""

REGISTERS = {'gpioa_idr', 'gpioe_idr'}


def lower_gpio_inputs(tokens, path):
    from .frontend import CompatibilityError

    keys = [token.text.casefold() for token in tokens]
    edits = []
    for i, key in enumerate(keys):
        if key not in REGISTERS or (i >= 2 and keys[i-2:i] == ['sbit','at']):
            continue
        token = tokens[i]
        if (i and keys[i-1] in ('.','@','^')) or keys[i+1:i+2] in ([':='],['.'],['[']):
            raise CompatibilityError(path, token, 'MP024', 'GPIO IDR requires a direct word read')
        call = 'MikroCompat.__APCVolatileLoad32(@MikroClockRegistersH7.' + token.text + ')'
        edits.append((token.start,token.end,call))
    return edits


H743_BSRR = {'gpioa_bsrr': 0x58020018, 'gpioc_bsrr': 0x58020818}
H743_WORDS = frozenset(H743_BSRR) | {'gpiob_idr'}


def _unsigned_word(token):
    text = token.text
    if token.kind == 'hex':
        digits = text[1:] if text.startswith('$') else text[2:]
        return 1 <= len(digits) <= 8
    return (token.kind == 'number' and text.isascii() and text.isdecimal()
            and len(text) <= 10 and int(text) <= 0xffffffff)


def lower_h743_gpio_words(tokens, path, project):
    """H743VI input snapshots and write-only BSRR commands. Never read a BSRR."""
    from .callback_project import Module
    from .const_pointers import enum_declarations
    from .frontend import CompatibilityError
    from .sbit_bindings import public_names
    from .scoped_aliases import declared_names

    keys = [t.text.lower() for t in tokens]
    hits = [i for i, key in enumerate(keys) if key in H743_WORDS
            and not (i >= 2 and keys[i-2:i] == ['sbit', 'at'])]
    if not hits:
        return []

    def fail(i, reason):
        raise CompatibilityError(path, tokens[i], 'MP024', reason)

    module = Module(tokens, path)
    protected = H743_WORDS | {'system', 'mikrocompat'}
    local = {keys[i] for i in declared_names(module) | enum_declarations(module)}
    if protected & (local | {module.name}):
        fail(hits[0], 'H743 GPIO access requires unshadowed register and runtime names')
    for dependency, _ in module.imports:
        matches = [m for m in getattr(project, 'modules', ()) if m.is_unit and m.name == dependency]
        if len(matches) != 1 or protected & public_names(matches[0]):
            fail(hits[0], 'H743 GPIO access requires unambiguous direct imports')

    edits = []
    for i in hits:
        key, token = keys[i], tokens[i]
        before = keys[i-1] if i else ''
        after = keys[i+1:i+2]
        if key == 'gpiob_idr':
            if not ((before == ':=' and after in ([';'], ['end'], ['else']))
                    or (before in ('(', ':=', 'if', 'while', 'until') and after == ['and'])):
                fail(i, 'GPIOB_IDR requires a direct or masked input read')
            read = 'MikroCompat.__APCVolatileLoad32(@System.PLongWord($58020410)^)'
            edits.append((token.start, token.end, read))
        else:
            if (before not in ('begin', ';', 'then', 'else', 'do', 'repeat', ':') or after != [':=']
                    or i+3 >= len(keys) or keys[i+3] not in (';', 'end', 'else')
                    or not _unsigned_word(tokens[i+2])):
                fail(i, 'GPIO BSRR requires direct assignment of an unsigned 32-bit literal')
            store = 'MikroCompat.__APCVolatileStore32(@System.PLongWord($%08X)^' % H743_BSRR[key]
            edits.extend(((token.start, token.end, store),
                          (tokens[i+1].start, tokens[i+1].end, ','),
                          (tokens[i+2].end, tokens[i+2].end, ')')))
    return edits
