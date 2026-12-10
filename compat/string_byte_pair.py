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
