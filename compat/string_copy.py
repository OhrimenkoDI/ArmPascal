"""Bound the user-declared legacy Copy procedure independently of System.Copy."""


def copy_signature(module, index):
    keys, tokens = module.keys, module.tokens
    signature = ['(', 'var', None, ',', None, ':', 'string', ';', None, ',', None, ':', 'word', ')', ';']
    if keys[index-1] != 'procedure' or index+len(signature) >= len(keys):
        return False
    return all(tokens[j].kind == 'id' if key is None else keys[j] == key
               for j, key in enumerate(signature, index+1))


def scalar_arguments(keys, start):
    depth, separators = 0, []
    for i in range(start,len(keys)):
        key = keys[i]
        if key in ('(', '['):
            depth += 1
        elif key == ')' and depth == 0:
            return len(separators) == 1 and start < separators[0] < i-1
        elif key in (')', ']'):
            depth -= 1
        elif depth == 0 and key == ',':
            separators.append(i)
        elif depth == 0 and key == ';':
            break
    return False


def visible_copy_calls(module, project, variables):
    """Return verified Copy opening parentheses for direct module calls."""
    keys = module.keys
    candidates = [i for i in range(1,len(keys)-6)
                  if keys[i:i+2] == ['copy','('] and keys[i-1] in ('begin',';','then','else','do',':')
                  and keys[i+3] == keys[i+5] == ',' and keys[i+2] in variables and keys[i+4] in variables
                  and all(not (variables[key].readonly or variables[key].character_array) for key in (keys[i+2],keys[i+4]))]
    if not candidates or project is None or any(key in ('object','class') for key in keys):
        return set()

    from .const_pointers import enum_declarations
    from .scoped_aliases import declared_names
    from .with_scopes import structured_with_end

    with_scopes = []
    for i, key in enumerate(keys):
        if key!='with':
            continue
        end = structured_with_end(module.tokens,keys,i)
        if end is None:
            return set()
        with_scopes.append((i,end))
    candidates = [i for i in candidates if not any(start<=i<=end for start,end in with_scopes)]
    if not candidates:
        return set()

    if any(keys[i] == 'copy' for i in declared_names(module) | enum_declarations(module)):
        return set()
    bindings = {}
    for dependency, position in module.imports:
        owners = [m for m in project.modules if m.is_unit and m.name == dependency]
        if len(owners) != 1:
            return set()
        owner = owners[0]
        start = module.boundary if module.is_unit and not module.public(position) else 0
        for i in declared_names(owner) | enum_declarations(owner):
            if owner.public(i) and owner.keys[i] == 'copy':
                identity = owner.name, i
                if identity not in bindings or start < bindings[identity][1]:
                    bindings[identity] = copy_signature(owner,i), start
    if len(bindings) != 1:
        return set()
    verified, start = next(iter(bindings.values()))
    if not verified:
        return set()
    return {i+1 for i in candidates if i >= start and scalar_arguments(keys,i+6)}
