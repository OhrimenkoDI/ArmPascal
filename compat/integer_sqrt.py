"""Lower the verified F401 assignment of a square root to a legacy Integer."""

from .callback_project import Module
from .ram_scopes import ScalarScopes
from .scoped_aliases import declared_names


LIBRARY = 'integer-sqrt-f401'
HELPER = 'mikrosqrtint16'


def lower_integer_sqrt(tokens, path, libraries, project=None):
    if LIBRARY not in libraries:
        return []
    keys = [token.text.lower() for token in tokens]
    candidates = []
    for i in range(2, len(keys)-1):
        if keys[i-1:i+2] != [':=', 'sqrt', '('] or tokens[i-2].kind != 'id':
            continue
        if i >= 3 and keys[i-3] in {'.', '@', '^'}:
            continue
        depth, end = 1, i+2
        while end < len(keys) and depth:
            depth += int(keys[end] == '(') - int(keys[end] == ')')
            end += 1
        if not depth and keys[end:end+1] in ([';'], ['end'], ['else'], ['until']):
            candidates.append(i)
    if not candidates or 'with' in keys:
        return []

    module = Module(tokens, path)
    imported = {name for name, _ in module.imports}
    for other in getattr(project, 'modules', ()):
        if other.name in imported and any(other.public(i) and other.keys[i] in ('sqrt', 'integer') for i in declared_names(other)):
            return []

    def unsupported(index, reason):
        raise ValueError(index, reason)

    try:
        scopes = ScalarScopes(module, {'integer': 'int16'}, unsupported)
    except ValueError:
        return []
    if {'sqrt', 'integer'}.intersection(scopes.names):
        return []

    edits = []
    for i in candidates:
        try:
            target = scopes.resolve(i-2)
        except ValueError:
            continue
        if target.kind == 'int16':
            edits.append((tokens[i].start, tokens[i].end, 'MikroSqrtInt16'))
    return edits
