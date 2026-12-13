"""Prevent implicit narrowing in direct legacy procedure calls.

This is a diagnostic only. Never rewrite a value, guess an overload, or
evaluate an expression containing a name (in particular, an explicit cast).
"""
from .callback_project import Module
from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .record_constants import RANGES
from .sbit_calls import argument_spans
from .scoped_aliases import declared_names


def _integer(tokens, first, stop):
    """Recognize the complete signed literal sum, without intermediate narrowing."""
    if stop-first > 64:
        return None
    pos = first

    def expression():
        nonlocal pos
        result = 0
        sign = 1
        if pos < stop and tokens[pos].text in ('+', '-'):
            sign = -1 if tokens[pos].text == '-' else 1
            pos += 1
        while pos < stop:
            token = tokens[pos]
            pos += 1
            text = token.text
            if text == '(':
                value = expression()
                if pos >= stop or tokens[pos].text != ')':
                    raise ValueError
                pos += 1
            elif token.kind == 'hex':
                digits = text[1:] if text.startswith('$') else text[2:]
                if len(digits) > 8:
                    raise ValueError
                value = int(digits, 16)
            elif token.kind == 'number' and len(text) <= 10 and text.isascii() and text.isdecimal():
                value = int(text)
            else:
                raise ValueError
            result += sign * value
            if pos == stop or tokens[pos].text not in ('+', '-'):
                return result
            sign = -1 if tokens[pos].text == '-' else 1
            pos += 1
        raise ValueError

    try:
        value = expression()
    except ValueError:
        return None
    return value if pos == stop else None


def _signature(module, owner, begin):
    """A plain procedure, grouped or separate value parameters and no modifiers."""
    keys = module.keys
    if keys[owner-1] != 'procedure' or keys[owner+1] != '(':
        return None
    pos = owner + 2
    params = []
    seen = set()
    while pos < begin and module.tokens[pos].kind == 'id' and keys[pos] not in seen:
        seen.add(keys[pos])
        params.append(pos)
        pos += 1
        if keys[pos] == ',':
            pos += 1
            continue
        if keys[pos] != ':' or keys[pos+1] not in ('byte', 'word', 'dword'):
            return None
        pos += 2
        if keys[pos:pos+2] == [')',';'] and keys[pos+2] in ('begin','var','type','const'):
            return params
        if keys[pos] != ';':
            return None
        pos += 1
    return None


def check_argument_constants(tokens, path):
    from .frontend import CompatibilityError

    if not tokens or tokens[0].text.lower() != 'program':
        return
    words = {t.text.lower() for t in tokens if t.kind == 'id'}
    if ('procedure' not in words or not words.intersection(('word','byte'))
            or words.intersection(('uses','asm','with','class','object','operator','external','forward'))
            or any(t.kind == 'directive' for t in tokens)):
        return

    def reject(_position, _message):
        raise ValueError

    module = Module(tokens, path)
    keys = module.keys
    names = {}
    for p in declared_names(module) | enum_declarations(module) | {1}:
        names.setdefault(keys[p], set()).add(p)
    types = {'byte':'byte', 'word':'word', 'dword':'dword'}
    if types.keys() & names.keys():
        return
    try:
        scopes = ScalarScopes(module, types, reject)
    except ValueError:
        return
    signatures = {}
    for owner, (begin, end) in scopes.bodies.items():
        name = keys[owner]
        if names.get(name) != {owner}:
            continue
        params = _signature(module, owner, begin)
        if not params:
            continue
        bindings = {b.declaration:b.kind for p in params for b in scopes.names.get(keys[p], ())
                    if b.scope == owner and b.storage == 'value-parameter' and b.kind in types}
        if all(p in bindings for p in params):
            signatures[name] = end, [(tokens[p].text, bindings[p]) for p in params]

    for pos, name in enumerate(keys):
        if (name not in signatures or keys[pos+1:pos+2] != ['(']
                or keys[pos-1] not in ('begin',';','then','else','do','repeat',':')):
            continue
        end, params = signatures[name]
        if pos <= end:
            continue
        args = argument_spans(keys, pos+1)
        if len(args) != len(params):
            continue
        for (first, stop), (formal, kind) in zip(args, params):
            if kind not in ('word', 'byte'):
                continue
            value = _integer(tokens, first, stop)
            limit = RANGES[kind][1]
            if value is not None and not 0 <= value <= limit:
                raise CompatibilityError(path, tokens[first], 'MP047',
                    f'Constant argument {value} for {tokens[pos].text}.{formal} '
                    f'is outside {kind} range 0..{limit}')
