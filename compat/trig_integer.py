"""Bounded sums of scaled System.Sin calls cast to legacy signed Integer."""
from decimal import Decimal, InvalidOperation

from .callback_project import Module
from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .sbit_bindings import public_names
from .sbit_calls import argument_spans
from .scoped_aliases import declared_names


RESERVED = {'integer','sin','real','single','system','mikrocompat'}


def unsupported(index, reason):
    raise ValueError(reason)


def proven(module, scopes, first, end):
    keys, tokens = module.keys, module.tokens
    # Keep every floating operation in its original evaluation order.
    # Bound by the sum of absolute coefficients, independent of phase.
    bound = Decimal(0)
    while first < end:
        if (first+5 >= end or tokens[first].kind != 'real_number'
                or keys[first+1:first+4] != ['*','sin','(']):
            return False
        try:
            weight = Decimal(keys[first])
            if not weight.is_finite() or not 0 <= weight <= 32767:
                return False
            bound += weight
        except InvalidOperation:
            return False
        if bound > 32767:
            return False
        pos = first+4
        if tokens[pos].kind == 'real_number' and keys[pos+1]=='*':
            pos += 2
        if pos >= end or tokens[pos].kind != 'id':
            return False
        try:
            scopes.resolve(pos)
        except ValueError:
            return False
        pos += 1
        if pos+1 < end and keys[pos] in ('+','-') and tokens[pos+1].kind == 'real_number':
            pos += 2
        if pos >= end or keys[pos] != ')':
            return False
        if pos+1 == end:
            return True
        if keys[pos+1] not in ('+','-'):
            return False
        first = pos+2
    return False


def lower_trig_integer(tokens, path, target, project, edits):
    if target != 'STM32H743VI' or not any(t.text.lower() == 'sin' for t in tokens):
        return []
    module = Module(tokens,path)
    keys = module.keys
    names = {keys[i] for i in declared_names(module) | enum_declarations(module)}
    if (RESERVED.intersection(names | {module.name})
            or {'with','operator','object','class'}.intersection(keys)):
        return []
    for dependency, _ in module.imports:
        units = [m for m in getattr(project,'modules',()) if m.is_unit and m.name == dependency]
        if len(units) != 1 or RESERVED.intersection(public_names(units[0])):
            return []
    try:
        scopes = ScalarScopes(module, {'real':'single', 'single':'single'}, unsupported)
    except ValueError:
        return []
    result = []
    for i in range(1,len(keys)-3):
        if keys[i-1] == '.' or keys[i:i+2] != ['integer','(']:
            continue
        args = argument_spans(keys,i+1)
        if len(args) != 1 or not proven(module,scopes,*args[0]):
            continue
        stop = tokens[args[0][1]].end
        if any(left < stop and right > tokens[i].start for left,right,_ in edits):
            continue
        result.extend(((tokens[i].start,tokens[i].end,
                        'System.SmallInt(MikroCompat.MikroTruncExtendedToSigned'),
                       (stop,stop,')')))
    return result
