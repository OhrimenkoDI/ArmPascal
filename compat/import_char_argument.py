"""Preserve the ordinal value of a pointed-to Char passed by value to Byte."""
from .callback_project import Module
from .chararrays import char_arrays
from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .sbit_bindings import named_with_scopes, public_names
from .scoped_aliases import declared_names


RESERVED = {'system','byte','word','char'}
UNSUPPORTED = {'overload','operator','class','object'}


def unsupported(index, reason):
    raise ValueError(reason)


def byte_consumer(unit, name):
    keys = unit.keys
    indices = sorted({i for i in unit.declarations if keys[i] == name})
    if len(indices)!=2 or not unit.public(indices[0]) or unit.public(indices[1]):
        return False
    if UNSUPPORTED.intersection(keys) or 'byte' in {keys[i] for i in declared_names(unit) | enum_declarations(unit)}:
        return False
    for i in indices:
        if (keys[i-1]!='procedure' or keys[i+1:i+2]!=['('] or unit.tokens[i+2].kind!='id'
                or keys[i+3:i+7]!=[':','byte',')',';']):
            return False
    try:
        scopes = ScalarScopes(unit,{},unsupported)
    except ValueError:
        return False
    return indices[1] in scopes.bodies


def char_storage(unit, ptr, idx):
    keys = unit.keys
    if UNSUPPORTED.intersection(keys) or RESERVED.intersection(
            keys[i] for i in declared_names(unit) | enum_declarations(unit)):
        return False
    try:
        scopes = ScalarScopes(unit,{},unsupported)
    except ValueError:
        return False
    position = {}
    for name in (ptr,idx):
        bindings = [b for b in scopes.names.get(name,()) if not b.scope]
        if len(bindings)!=1 or bindings[0].storage!='module' or not unit.public(bindings[0].declaration):
            return False
        position[name] = bindings[0].declaration
    p, i = position[ptr], position[idx]
    return (keys[i+1:i+4] in ([':','byte',';'], [':','word',';'])
            and keys[p+1:p+4]==[':','^','array'] and p+3 in char_arrays(unit.tokens))


def imported_char_arguments(tokens, path, project, edits):
    if not project:
        return []
    keys = [t.text.lower() for t in tokens]
    sites = [i for i in range(1,len(keys)-8)
             if keys[i-1] in ('begin',';','then','else','do','repeat',':')
             and keys[i+1]=='(' and keys[i+3:i+5]==['^','[']
             and keys[i+6:i+8]==[']',')'] and keys[i+8] in (';','end','else')
             and all(tokens[j].kind=='id' for j in (i,i+2,i+5))]
    if not sites or UNSUPPORTED.intersection(keys):
        return []
    module = Module(tokens,path)
    ranges = named_with_scopes(module)
    if ranges is None:
        return []
    local = {keys[i] for i in declared_names(module) | enum_declarations(module)} | {module.name}
    if RESERVED & local:
        return []
    owners = {}
    for name, pos in module.imports:
        matches = [u for u in project.modules if u.is_unit and u.name==name]
        if len(matches)!=1:
            return []
        unit, = matches
        exports = public_names(unit)
        if RESERVED & exports:
            return []
        for symbol in exports:
            owners.setdefault(symbol,[]).append((unit,pos))
    result = []
    for i in sites:
        names = keys[i], keys[i+2], keys[i+5]
        if (any(first <= i <= end for first,end in ranges)
                or any(name in local or len(owners.get(name,()))!=1 or owners[name][0][1]>=i
                       for name in names)):
            continue
        consumer, source, index = (owners[name][0][0] for name in names)
        if (source is not index or not char_storage(source,*names[1:])
                or not byte_consumer(consumer,names[0])):
            continue
        start, stop = tokens[i+2].start, tokens[i+6].end
        if not any(left < stop and right > start for left,right,_ in edits):
            result.extend(((start,start,'System.Byte('),(stop,stop,')')))
    return result
