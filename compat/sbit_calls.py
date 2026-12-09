"""Direct sbit arguments for checked value parameter signatures."""


CRC_SIGNATURE = ('(', 'var', None, ',', None, ':', 'string', ';', None, ':', 'byte',
                 ';', None, ':', 'boolean', ')', ';')
INTEGER_SIGNATURE = ('(', None, ':', 'byte', ';', None, ':', 'integer', ')', ';')


def procedure_header(module, index, signature):
    keys, tokens = module.keys, module.tokens
    if keys[index-1] != 'procedure' or index+len(signature) >= len(keys):
        return False
    return all(tokens[j].kind=='id' if key is None else keys[j]==key
               for j,key in enumerate(signature,index+1))


def argument_spans(keys, opening):
    first = opening + 1
    spans, delimiters = [], []
    for i in range(first,len(keys)):
        key = keys[i]
        if not delimiters and key in (',',')'):
            if first == i:
                break
            spans.append((first,i))
            if key == ')':
                return spans
            first = i+1
        elif key in ('(','['):
            delimiters.append(key)
        elif key in (')',']'):
            if not delimiters or delimiters.pop()!=('(' if key==')' else '['):
                break
        elif key == ';':
            break
    return ()


def safe_count(module, start, end):
    keys, tokens = module.keys, module.tokens
    if end == start+4 and keys[start:start+2] == ['length','('] and keys[end-1] == ')':
        return tokens[start+2].kind == 'id'
    if end == start+1 and tokens[start].kind in ('number','hex'):
        return True
    if tokens[start].kind!='id' or (end!=start+1 and (end!=start+3 or keys[start+1]!='-' or tokens[end-1].kind!='number')):
        return False
    # Counts with routine calls could change the bit before it is read.
    from .scoped_aliases import declared_names
    declarations = [i for i in declared_names(module) if keys[i] == keys[start]]
    if len(declarations) != 1:
        return False
    declaration = declarations[0]
    return keys[declaration-1]!='function' and keys[declaration+1:declaration+4]==[':','byte',';']


def boolean_arguments(module, project, bindings):
    if not bindings or project is None:
        return []
    keys, tokens = module.keys, module.tokens
    calls = []
    for i,key in enumerate(keys[1:-1],1):
        if tokens[i].kind!='id' or keys[i+1]!='(' or keys[i-1] not in ('begin',';','then','else','do',':'):
            continue
        spans = argument_spans(keys,i+1)
        if len(spans)!=4 or any(end!=start+1 or tokens[start].kind!='id' for start,end in spans[:2]):
            continue
        start,end = spans[3]
        if end==start+3 and keys[start] in bindings and keys[start+1]=='=' and keys[start+2] in ('0','1'):
            if safe_count(module,*spans[2]):
                calls.append((i,key,start,end))
    return public_argument_calls(module,project,calls,{'byte','boolean','string'},CRC_SIGNATURE)


def integer_arguments(module, project, bindings, *, allow_named=False):
    if project is None or (not bindings and not allow_named):
        return []
    keys, tokens = module.keys, module.tokens
    calls = []
    for i, key in enumerate(keys[1:-1],1):
        if tokens[i].kind!='id' or keys[i+1]!='(' or keys[i-1] not in ('begin',';','then','else','do',':'):
            continue
        spans = argument_spans(keys,i+1)
        if len(spans)!=2 or spans[0][1]!=spans[0][0]+1:
            continue
        (number,_), (start,end) = spans
        token = tokens[number]
        if token.kind not in ('number','hex'):
            continue
        try:
            byte = int(keys[number].removeprefix('$'),16 if token.kind=='hex' else 10)
        except ValueError:
            continue
        binding = bindings.get(keys[start]) if end==start+1 else None
        named = allow_named and end-start>=5 and keys[start+1]=='.'
        if 0<=byte<=255 and (named or (binding is not None and binding.ram_width==32)):
            calls.append((i,key,start,end))
    return public_argument_calls(module,project,calls,{'byte','integer'},INTEGER_SIGNATURE)


def public_argument_calls(module, project, calls, builtins, signature):
    if not calls:
        return []

    from .const_pointers import enum_declarations
    from .sbit_bindings import public_names
    from .scoped_aliases import declared_names
    keys = module.keys
    local_names = {keys[i] for i in declared_names(module) | enum_declarations(module)}
    units = {}
    for owner in project.modules:
        if owner.is_unit:
            units.setdefault(owner.name,[]).append(owner)
    owners = {}
    for dependency, position in module.imports:
        matches = units.get(dependency,())
        if len(matches) != 1:
            return []
        start = module.boundary if module.is_unit and not module.public(position) else 0
        owners[dependency] = matches[0], min(start,owners.get(dependency,(None,start))[1])

    result = []
    exports = [(owner,start,public_names(owner)) for owner,start in owners.values()]
    for i,name,start,end in calls:
        if name in local_names:
            continue
        visible = [owner for owner,available,names in exports if available<=i and name in names]
        if len(visible)!=1:
            continue
        owner = visible[0]
        headers = {n for n in owner.declarations if owner.public(n) and owner.keys[n]==name}
        if len(headers)!=1 or not procedure_header(owner,next(iter(headers)),signature):
            continue
        if builtins & {owner.keys[n] for n in owner.declarations if owner.public(n)}:
            continue
        if any(len(units.get(dependency,()))!=1 or builtins & public_names(units[dependency][0])
               for dependency,position in owner.imports if owner.public(position)):
            continue
        result.append((start,end))
    return result
