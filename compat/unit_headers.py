"""Preserve implementation formal names for equivalent legacy unit headers."""

from collections import defaultdict

from .callback_project import Module
from .ram_scopes import ScalarScopes
from .records import parameter_regions


MODES = {'const', 'var', 'out', 'constref'}


def match_unit_formal_names(tokens, path):
    keys = [token.text.lower() for token in tokens]
    if not keys or keys[0] != 'unit' or 'implementation' not in keys:
        return []
    module = Module(tokens, path)
    regions = {start: end for start, end, _ in parameter_regions(tokens)}
    if not regions:
        return []

    def unsupported(index, reason):
        raise ValueError(index, reason)

    try:
        scopes = ScalarScopes(module, {}, unsupported)
    except ValueError:
        return []

    def signature(routine):
        names, types = [], []
        start = routine+3
        while start in regions:
            end = regions[start]
            mode = keys[start] if start < end and keys[start] in MODES else 'value'
            first = start+(mode != 'value')
            colon = next((i for i in range(first, end) if keys[i] == ':'), end)
            formals = list(range(first, colon, 2))
            if (not formals or colon == end or colon+1 == end or (colon-first) % 2 == 0
                    or any(tokens[i].kind != 'id' for i in formals)
                    or any(keys[i] != ',' for i in range(first+1, colon, 2))
                    or {'=', 'procedure', 'function'}.intersection(keys[colon+1:end])):
                return None
            names.extend(formals)
            types.extend([(mode, tuple(keys[colon+1:end]))] * len(formals))
            start = end+1
            if keys[end] == ')':
                break
        else:
            return None
        tail = next((i for i in range(start, len(keys)) if keys[i] == ';'), len(keys))
        result = tuple(keys[start:tail])
        if (tail == len(keys) or (keys[routine] == 'function' and (not result or result[0] != ':'))
                or (keys[routine] == 'procedure' and result)):
            return None
        return (keys[routine], keys[routine+1], tuple(types), result), names

    interface, implementation = defaultdict(list), defaultdict(list)
    for i, key in enumerate(keys[:-3]):
        if key not in ('procedure', 'function') or tokens[i+1].kind != 'id' or keys[i+2] != '(':
            continue
        if module.public(i):
            if i in scopes.fields:
                continue
            headers = interface
        elif i+1 in scopes.bodies:
            headers = implementation
        else:
            continue
        match = signature(i)
        if match:
            key, names = match
            headers[key].append(names)

    edits = []
    for key in interface.keys() & implementation.keys():
        if len(interface[key]) != 1 or len(implementation[key]) != 1:
            continue
        for declared, actual in zip(interface[key][0], implementation[key][0]):
            if keys[declared] != keys[actual]:
                edits.append((tokens[declared].start, tokens[declared].end, tokens[actual].text))
    return edits
