"""Keep private fixed-string results in the ARM backend's result storage."""

from dataclasses import replace

from .callback_project import Module
from .capacities import CapacityConstants
from .ram_scopes import ScalarScopes


def prepare_fixed_results(tokens, path):
    keys = [token.text.casefold() for token in tokens]
    kinds = {'byte', 'word', 'dword', 'short', 'integer', 'longint'}
    headers = [i for i in range(len(keys)-10) if keys[i] == 'function'
               and tokens[i+1].kind == tokens[i+3].kind == 'id'
               and keys[i+2] == '(' and keys[i+4] == ':' and keys[i+5] in kinds
               and keys[i+6:i+10] == [')', ':', 'string', '[']]
    if not headers:
        return tokens, {}, {}, set(), [], []

    def unsupported(_index, _message):
        raise ValueError

    module = Module(tokens, path)
    try:
        scopes = ScalarScopes(module, {}, unsupported)
    except ValueError:
        return tokens, {}, {}, set(), [], []

    constants = CapacityConstants(tokens)
    protected, aliases, calls = set(), {}, {}
    edited = list(tokens)
    edits, renames = [], []
    for i in headers:
        name, scope, result_type = keys[i+1], i+1, i+8
        if module.public(i) or scope not in scopes.bodies:
            continue
        if {binding.declaration for binding in scopes.names.get(name, ())} != {scope}:
            continue
        try:
            capacity, closing = constants.string_capacity(result_type)
        except ValueError:
            continue
        if capacity > 255 or keys[closing+1:closing+2] != [';']:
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
        protected.add(tokens[result_type].start)
        generated_type = f'__APCString{capacity}'
        edits.extend(((tokens[result_type].start, tokens[closing].end, generated_type),
                      (tokens[first].start, tokens[first].start,
                       f'var {alias}: {generated_type} absolute Result;\n')))
        for j in uses:
            renames.append((tokens[j].start, tokens[j].end, alias))
            edited[j] = replace(tokens[j], text=alias)
    return edited, aliases, calls, protected, edits, renames
