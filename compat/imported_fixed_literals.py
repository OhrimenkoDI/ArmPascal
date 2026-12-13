"""Materialize separately writable fixed strings at imported statement calls."""
from .const_pointers import enum_declarations
from .literals import constant_string
from .ram_scopes import ScalarScopes
from .sbit_bindings import named_with_scopes, public_names
from .sbit_calls import argument_spans
from .string_var_literals import fixed_literal_header, fixed_literal_wrapper, unsupported


RESERVED = {'word', 'boolean', 'system', 'mikrostrings', 'string'}
UNSUPPORTED = {'class', 'object', 'label', 'operator', 'overload'}


def imported_signature(owner, name, aliases):
    from .strings import alias_candidates

    keys = owner.keys
    if UNSUPPORTED.intersection(keys) or RESERVED.intersection(public_names(owner)):
        return None
    declarations = sorted({i for i in owner.declarations if keys[i] == name})
    if len(declarations) != 2:
        return None
    public, implementation = declarations
    if not owner.public(public) or owner.public(implementation):
        return None
    try:
        scopes = ScalarScopes(owner, {}, unsupported)
    except ValueError:
        return None
    if implementation not in scopes.bodies or RESERVED.intersection(scopes.names):
        return None
    supplied = {}
    for i, _, _, size, parent in alias_candidates(owner.tokens):
        if (owner.public(i) and i < public and parent is None and size is not None
                and aliases.get(keys[i]) == size and len(scopes.names.get(keys[i], ())) == 1):
            supplied[keys[i]] = size
    buffers = fixed_literal_header(owner, public, supplied, boolean_function=True)
    other = fixed_literal_header(owner, implementation, supplied, boolean_function=True)
    if not buffers or not other:
        return None
    if [(k.lower(), n) for k, n in buffers] != [(k.lower(), n) for k, n in other]:
        return None
    unit = owner.tokens[1].text
    return unit+'.'+owner.tokens[public].text, [(unit+'.'+kind, size) for kind, size in buffers]


def imported_fixed_calls(module, project, aliases):
    from .frontend import CompatibilityError

    keys, tokens = module.keys, module.tokens
    if not project or not module.imports or not aliases or UNSUPPORTED.intersection(keys):
        return [], set()
    candidates = []
    for i in range(1, len(keys)-2):
        if (tokens[i].kind != 'id' or keys[i+1] != '('
                or keys[i-1] not in ('begin', ';', 'then', 'else', 'do', 'repeat', ':')):
            continue
        spans = argument_spans(keys, i+1)
        if (3 <= len(spans) <= 9 and keys[spans[-1][1]+1:spans[-1][1]+2] in ([';'], ['end'], ['else'])
                and all(stop == start+1 and tokens[start].kind == 'literal' for start, stop in spans[1:])):
            candidates.append((i, spans))
    if not candidates:
        return [], set()
    ranges = named_with_scopes(module)
    if ranges is None:
        return [], set()
    try:
        scopes = ScalarScopes(module, {}, unsupported)
    except ValueError:
        return [], set()
    placement = min(scopes.bodies)-1 if scopes.bodies else next(
        (i for i, key in enumerate(keys) if key == 'begin' and not module.is_unit), len(keys))
    local = set(scopes.names) | {keys[j] for j in enum_declarations(module)} | {module.name}
    if RESERVED & local:
        return [], set()
    owners = {}
    for dependency, position in module.imports:
        matches = [m for m in project.modules if m.is_unit and m.name == dependency]
        if len(matches) != 1 or position >= placement or dependency in local:
            return [], set()
        exports = public_names(matches[0])
        if RESERVED & exports:
            return [], set()
        owners[dependency] = matches[0], exports

    reserved = set(keys).union(*(exports for _, exports in owners.values()))
    edits, literals, signatures, wrappers = [], set(), {}, {}
    for call, spans in candidates:
        name = keys[call]
        if (call <= placement or name in local or any(first <= call <= last for first, last in ranges)):
            continue
        if name not in signatures:
            visible = [owner for owner, exports in owners.values() if name in exports]
            signatures[name] = imported_signature(visible[0], name, aliases) if len(visible) == 1 else None
        if not signatures[name]:
            continue
        callee, buffers = signatures[name]
        if len(spans) != len(buffers)+1:
            continue
        for (start, stop), (_, capacity) in zip(spans[1:], buffers):
            try:
                value = constant_string(tokens[start:stop])
            except ValueError as exc:
                raise CompatibilityError(module.path, tokens[start], 'MP016', str(exc)) from exc
            if len(value) > capacity:
                raise CompatibilityError(module.path, tokens[start], 'MP016',
                                         f'VAR string literal has {len(value)} bytes, but capacity is {capacity}')
            literals.add(tokens[start].start)
        if name not in wrappers:
            number = len(wrappers)
            while f'__apcimportedfixedliteral{number}' in reserved:
                number += 1
            wrapper = f'__APCImportedFixedLiteral{number}'
            reserved.add(wrapper.lower())
            wrappers[name] = wrapper
            at = tokens[placement].start
            edits.append((at, at, fixed_literal_wrapper(wrapper, callee, buffers)))
        edits.append((tokens[call].start, tokens[call].end, wrappers[name]))
    return edits, literals
