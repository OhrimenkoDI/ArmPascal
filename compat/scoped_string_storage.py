"""Keep disjoint local string and Char-array declarations distinct in the frontend."""

from .callback_project import Module
from .chararrays import char_arrays
from .ram_scopes import ScalarScopes


def rename_disjoint_string_locals(text, path):
    from .frontend import tokenize
    from .strings import declaration_names

    tokens = [token for token in tokenize(text, path) if token.kind not in ('comment', 'space')]
    keys = [token.text.casefold() for token in tokens]
    arrays = char_arrays(tokens)
    shapes, storage = {}, set()
    for i, key in enumerate(keys[:-1]):
        if key != ':':
            continue
        shape = None
        if keys[i+1:i+3] == ['string', '[']:
            end = next((j for j in range(i+3, len(keys)) if keys[j] in (']', ';')), len(keys))
            if keys[end:end+1] == [']']:
                shape = tuple(keys[i+1:end+1])
        elif i + 1 in arrays:
            _, end, _ = arrays[i+1]
            shape = tuple(keys[i+1:end+1])
        for declaration in declaration_names(tokens, i):
            name = keys[declaration]
            shapes.setdefault(name, set()).add(shape)
            if shape is not None:
                storage.add(declaration)
    candidates = {keys[index] for index in storage if len(shapes[keys[index]]) > 1}
    if not candidates:
        return []

    def unsupported(_index, _message):
        raise ValueError

    try:
        scopes = ScalarScopes(Module(tokens, path), {}, unsupported)
    except ValueError:
        return []

    edits = []
    used_names = set(keys)
    for name in sorted(candidates):
        bindings = scopes.names.get(name, ())
        if len(bindings) < 2:
            continue
        for binding in bindings:
            index, scope = binding.declaration, binding.scope
            if (index not in storage or binding.storage not in ('local', 'var-parameter')
                    or scope not in scopes.bodies):
                continue
            if binding.storage == 'var-parameter' and any(
                scopes.module.public(routine.declaration) for routine in scopes.names.get(keys[scope], ())
            ):
                continue
            if sum(other.scope == scope for other in bindings) != 1:
                continue
            first, last = scopes.bodies[scope]
            if {'with', 'goto', 'label'}.intersection(keys[scope:last]):
                continue
            alias = f'APCLocalText{index}'
            while alias.casefold() in used_names:
                alias += '_'
            used_names.add(alias.casefold())
            occurrences = [index]
            occurrences.extend(i for i in range(first+1, last)
                               if keys[i] == name and keys[i-1] not in ('.', '^') and i not in scopes.fields)
            edits.extend((tokens[i].start, tokens[i].end, alias) for i in occurrences)
    return edits
