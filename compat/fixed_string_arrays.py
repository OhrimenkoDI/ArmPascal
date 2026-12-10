"""Bind elements of direct one-dimensional arrays of named fixed strings."""

from .callback_project import Module
from .capacities import CapacityConstants
from .ram_scopes import ScalarScopes


ORDINALS = {kind: kind for kind in ('byte', 'word', 'integer', 'longint', 'dword', 'longword')}


def prepare_fixed_string_arrays(tokens, path, aliases, project, approved_with):
    from .frontend import CompatibilityError, Token
    from .sbit_bindings import public_names
    from .strings import alias_candidates, declaration_names
    from .with_scopes import structured_with_end

    keys = [token.text.casefold() for token in tokens]
    declarations = []
    for i in range(1, len(keys)-5):
        if keys[i-1:i+2] != [':', 'array', '[']:
            continue
        close = next((j for j in range(i+2, len(keys)) if keys[j] in (']', ';')), len(keys))
        if keys[close:close+2]!=[']','of'] or close+3>=len(keys) or keys[close+2] not in aliases:
            continue
        declarations.append((i,close))
    if not declarations:
        return tokens, set(), {}

    module = Module(tokens,path)
    constants = CapacityConstants(tokens)

    def fail(i, reason):
        raise CompatibilityError(path,tokens[i],'MP016',reason)

    def unresolved(_i, reason):
        raise ValueError(reason)

    # Scope resolution distinguishes ordinary arrays with the same spelling
    # in other routines, and validates the type of a variable index.
    try:
        scopes = ScalarScopes(module,ORDINALS,unresolved)
    except ValueError as exc:
        fail(declarations[0][0], str(exc))

    local_types = {index for index, _, _, _, _ in alias_candidates(tokens)}
    imported_types = {}
    for dependency, position in module.imports:
        owners = [owner for owner in getattr(project,'modules',()) if owner.is_unit and owner.name==dependency]
        for owner in owners:
            exported = public_names(owner)
            fixed_types = {owner.keys[i] for i,_,_,_,_ in alias_candidates(owner.tokens) if owner.public(i)}
            available = module.boundary if module.is_unit and not module.public(position) else 0
            for name in exported.intersection(aliases):
                imported_types.setdefault(name,[]).append((owner.name, available, name in fixed_types))

    def visible(name, position):
        bindings = scopes.names.get(name,())
        scope = scopes.owners[position]
        local = [binding for binding in bindings if scope and binding.scope==scope]
        return local or [binding for binding in bindings if binding.scope==0]

    arrays, types = {}, set()
    for i,close in declarations:
        if i in scopes.fields:
            continue
        names = declaration_names(tokens,i-1)
        if not names or keys[close+3]!=';':
            fail(i,'Fixed string arrays require ordinary direct VAR declarations')
        if keys[close+4:close+5] in (['absolute'],['volatile'],['sfr'],['section'],['external']):
            fail(i,'Placed fixed string arrays require a separate storage rule')
        ranges = [j for j in range(i+2,close) if keys[j] == '..']
        if len(ranges)!=1:
            fail(i,'Fixed string arrays require one dimension with explicit inclusive bounds')
        split, = ranges
        try:
            lower = constants.expression(i+2,split)
            upper = constants.expression(split+1,close)
        except ValueError as exc:
            fail(i,str(exc))
        if upper<lower:
            fail(i,'Fixed string array bounds are descending')

        type_index = close+2
        name = keys[type_index]
        capacity = aliases[name]
        local = visible(name,i)
        imported = {(owner, is_fixed) for owner,available,is_fixed in imported_types.get(name,())
                    if available<=i}
        if (capacity is None or not 1<=capacity<=65534
                or (local and (len(local)!=1 or local[0].declaration not in local_types
                               or local[0].declaration>=i))
                or (not local and (len(imported)!=1 or not next(iter(imported))[1]))):
            fail(type_index,'Fixed string array element type must resolve to one preceding string alias')

        for index in names:
            matches = [binding for binding in scopes.names.get(keys[index],())
                       if binding.declaration==index]
            if len(matches)!=1 or matches[0].storage not in ('local','module'):
                fail(index,'Fixed string arrays require ordinary direct VAR declarations')
            arrays[index] = (lower,upper,capacity)
        types.add(tokens[type_index].start)
    if not arrays:
        return tokens, types, {}

    with_ranges = [(i,structured_with_end(tokens,keys,i,approved_with))
                   for i,key in enumerate(keys) if key=='with']
    roots = {keys[i] for i in arrays}
    merged, accesses = [], {}
    i = 0
    while i<len(tokens):
        key = keys[i]
        if (key not in roots or keys[i+1:i+2]!=['['] or (i and keys[i-1] in ('.','^'))):
            merged.append(tokens[i])
            i += 1
            continue
        matches = [binding for binding in visible(key,i) if binding.declaration<i]
        if not any(binding.declaration in arrays for binding in matches):
            merged.append(tokens[i])
            i += 1
            continue
        if (len(matches)!=1 or any(first<i and (last is None or i<last) for first,last in with_ranges)
                or i+3>=len(tokens) or keys[i+3]!=']' or tokens[i+2].kind not in ('id','number','hex')):
            fail(i,'Fixed string array elements require one unambiguous array and a simple ordinal index')
        lower,upper,capacity = arrays[matches[0].declaration]
        index = i+2
        try:
            value = constants.expression(index,index+1)
        except ValueError:
            try:
                scopes.resolve(index)
            except ValueError:
                fail(index,'Fixed string array indices require an integer constant or a directly declared ordinal variable')
        else:
            if not lower<=value<=upper:
                fail(index,'Fixed string array index is out of bounds')

        expression = f'{tokens[i].text}[{tokens[index].text}]'
        descriptor = ('string',capacity)
        if accesses.get(expression.casefold(),descriptor) != descriptor:
            fail(i,'Fixed string array element has conflicting capacities across scopes')
        accesses[expression.casefold()] = descriptor
        first = tokens[i]
        merged.append(Token('id',expression,first.start,tokens[i+3].end,first.line,first.column))
        i += 4
    return merged, types, accesses
