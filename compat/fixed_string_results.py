"""Keep fixed-string functions in the ARM backend's result storage."""

from dataclasses import replace

from .callback_project import Module
from .capacities import CapacityConstants
from .ram_scopes import ScalarScopes


ORDINALS = {'byte', 'word', 'dword', 'short', 'integer', 'longint'}


def result_headers(tokens, keys):
    candidates = [i for i in range(len(keys)-10) if keys[i] == 'function'
                  and tokens[i+1].kind == tokens[i+3].kind == 'id'
                  and keys[i+2] == '(' and keys[i+4] == ':' and keys[i+5] in ORDINALS
                  and keys[i+6:i+10] == [')', ':', 'string', '[']]
    if not candidates:
        return {}
    constants = CapacityConstants(tokens)
    groups = {}
    for i in candidates:
        try:
            capacity, closing = constants.string_capacity(i+8)
        except ValueError:
            continue
        if capacity <= 255 and keys[closing+1:closing+2] == [';']:
            groups.setdefault(keys[i+1], []).append((i+1, closing, capacity))
    return groups


def visible_imported_calls(module, project, scopes):
    from .sbit_bindings import public_names

    seen = set(module.keys)
    owners_by_name, exports = {}, {}
    for dep, _ in module.imports:
        matches = [owner for owner in getattr(project, 'modules', ()) if owner.is_unit and owner.name == dep]
        if len(matches) != 1:
            continue
        owner, = matches
        names = public_names(owner) & seen
        for name in names:
            owners_by_name.setdefault(name, set()).add(owner.path)
        if 'overload' in owner.keys:
            continue
        for name, headers in result_headers(owner.tokens, owner.keys).items():
            if name not in names:
                continue
            public = [(scope,capacity) for scope,_,capacity in headers if owner.public(scope)]
            if len(public) != 1:
                continue
            (scope, capacity), = public
            declarations = {i for i in owner.declarations if owner.public(i) and owner.keys[i] == name}
            if declarations == {scope}:
                exports[name] = capacity
    return {name: capacity for name,capacity in exports.items()
            if len(owners_by_name[name]) == 1 and name not in scopes.names}


def prepare_fixed_results(tokens, path, project=None):
    keys = [token.text.casefold() for token in tokens]
    headers = result_headers(tokens, keys)
    empty = (tokens, {}, {}, set(), [], [])
    if not headers and (project is None or 'string' not in keys or 'uses' not in keys):
        return empty

    def unsupported(_index, _message):
        raise ValueError

    module = Module(tokens, path)
    try:
        scopes = ScalarScopes(module, {}, unsupported)
    except ValueError:
        return empty

    protected, aliases = set(), {}
    calls = visible_imported_calls(module, project, scopes)
    edited = list(tokens)
    edits, renames = [], []
    for name, variants in headers.items():
        declared = {scope for scope,_,_ in variants}
        if declared != {binding.declaration for binding in scopes.names.get(name, ())}:
            continue
        bodies = [(scope,capacity) for scope,_,capacity in variants if scope in scopes.bodies]
        if len(bodies) != 1 or len(variants) > 2:
            continue
        (scope, capacity), = bodies
        if any(size != capacity or (index != scope and not module.public(index)) for index,_,size in variants):
            continue
        if any(binding.scope in (0, scope) for binding in scopes.names.get('result', ())):
            continue
        first, last = scopes.bodies[scope]
        if {'with', 'goto', 'label'}.intersection(keys[first:last]):
            continue
        uses = [j for j in range(first+1, last) if keys[j] == 'result' and keys[j-1] != '.']
        if not uses:
            continue
        alias = f'__APCStringResult{scope}'
        aliases[alias.casefold()] = capacity
        calls[name] = capacity
        generated_type = f'__APCString{capacity}'
        for index,closing,_ in variants:
            result_type = index + 7
            protected.add(tokens[result_type].start)
            edits.append((tokens[result_type].start, tokens[closing].end, generated_type))
        edits.append((tokens[first].start, tokens[first].start,
                      f'var {alias}: {generated_type} absolute Result;\n'))
        for j in uses:
            renames.append((tokens[j].start, tokens[j].end, alias))
            edited[j] = replace(tokens[j], text=alias)
    return edited, aliases, calls, protected, edits, renames
