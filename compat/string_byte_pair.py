"""Recognize a checked pair of consecutive byte indices before string reads."""

from .ram_scopes import ScalarScopes


def byte_pair_guard(module, index, strings):
    keys, tokens = module.keys, module.tokens
    if (index < 5 or index + 37 > len(keys)
            or keys[index-3:index] != ['+', '1', '>=']
            or keys[index-5] != 'if' or tokens[index-4].kind != 'id'
            or keys[index+4:index+7] != ['then', 'exit', ';']):
        return None

    first, source = keys[index-4], keys[index+2]
    storage = strings.get(source)
    if storage is None or storage.character_array or storage.capacity is None or storage.capacity > 255:
        return None

    start = index + 7
    callee, high, low = keys[start+2], keys[start+9], keys[start+25]
    if any(tokens[i].kind != 'id' for i in (start+2, start+9, start+25)):
        return None
    read_first = ['if', 'not', callee, '(', source, '[', first, ']', ',', high, ')', 'then', 'exit', ';']
    read_second = ['if', 'not', callee, '(', source, '[', first, '+', '1', ']', ',', low, ')', 'then', 'exit', ';']
    if high == low or keys[start:start+30] != read_first + read_second:
        return None

    def unsupported(_index, _message):
        raise ValueError

    try:
        scopes = ScalarScopes(module, {'byte': 'byte'}, unsupported)
        binding = scopes.resolve(index-4)
    except ValueError:
        return None
    if binding.kind == 'byte' and binding.storage in ('local', 'value-parameter'):
        return index - 4
    return None


def byte_length_threshold(module, length, project):
    '''Find a Byte index plus a constant in a strict string-length guard.'''
    keys, tokens = module.keys, module.tokens
    if keys[length+4:length+5]==['>']:
        start, first, end = length-1, length+5, length+8
    elif length>=5 and keys[length-1]=='<':
        start, first, end = length-5, length-4, length+4
    else:
        return None
    if start<0 or end>=len(keys) or keys[first+1]!='+':
        return None
    closing = {'(':')', 'if':'then', 'while':'do'}.get(keys[start])
    if keys[end]!=closing:
        return None
    index, constant = first, first+2
    if tokens[constant].kind=='id':
        index, constant = constant, index
    if tokens[index].kind!='id' or tokens[constant].kind not in ('number','hex'):
        return None

    from .capacities import CapacityConstants
    from .const_pointers import enum_declarations
    from .record_members import has_storage_modifier
    from .scoped_aliases import declared_names
    from .sbit_bindings import public_names

    protected = {'byte','longword','system'}
    declared = {keys[i] for i in declared_names(module) | enum_declarations(module)}
    if (module.name in protected or declared & protected
            or {'with','object','class'}.intersection(keys)):
        return None
    for dependency,_ in module.imports:
        owners = [owner for owner in getattr(project,'modules',()) if owner.is_unit and owner.name==dependency]
        if len(owners)!=1 or protected.intersection(public_names(owners[0])):
            return None

    def unsupported(*_):
        raise ValueError

    try:
        jump = CapacityConstants(tokens).expression(constant,constant+1)
        scopes = ScalarScopes(module,{'byte':'byte'},unsupported)
        binding = scopes.resolve(index)
    except ValueError:
        return None
    if jump>255 or has_storage_modifier(module,binding.declaration):
        return None
    return start,end,first+1,index
