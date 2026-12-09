"""Resolve single Char value parameters in local and directly imported functions."""

from .ascii import ordinal
from .ram_scopes import ScalarScopes


def char_headers(module):
    keys, tokens = module.keys, module.tokens
    signatures = {}
    for i in range(len(keys)-9):
        if (keys[i]!='function' or tokens[i+1].kind!='id' or keys[i+2]!='(' or tokens[i+3].kind!='id'
                or keys[i+4:i+10]!=[':','char',')',':','byte',';']):
            continue
        name = keys[i+1]
        signatures.setdefault(name,[]).append((i+1,i+3,i+9))
    return signatures


def char_signatures(module, scopes, imports, signatures):
    keys = module.keys
    verified = {}
    for name, headers in signatures.items():
        if name in imports or {bind.declaration for bind in scopes.names.get(name,())}!={scope for scope,_,_ in headers}:
            continue
        if len(headers)==1 and headers[0][0] in scopes.bodies:
            body_header = headers[0]
        elif len(headers)==2 and module.public(headers[0][0]) and headers[1][0] in scopes.bodies:
            body_header = headers[1]
        else:
            continue
        scope, parameter, _ = body_header
        names = [bind for bind in scopes.names.get(keys[parameter],()) if bind.scope==scope]
        if len(names)==1 and names[0].kind=='char' and names[0].storage=='value-parameter':
            verified[name] = (headers[0][2],parameter,scopes.bodies[scope])
    return verified


def local_char_values(module, project, strings):
    keys,tokens = module.keys,module.tokens
    empty = (set(),set(),[],set(),set())
    headers = char_headers(module)
    if not headers and (not module.imports or 'char' not in keys):
        return empty
    if any(key in ('class','object','overload','operator','label') for key in keys):
        return empty

    from .sbit_bindings import named_with_scopes, public_names
    with_scopes = named_with_scopes(module)
    if with_scopes is None:
        return empty
    inside_with = {i for first,last in with_scopes for i in range(first,last+1)}
    imported = set()
    imported_sources = {}
    imported_calls = {}
    seen = set(keys)
    for dependency, position in module.imports:
        owners = [owner for owner in getattr(project,'modules',()) if owner.is_unit and owner.name==dependency]
        if len(owners)!=1:
            return empty
        owner, = owners
        names = public_names(owner)
        imported.update(names)
        for name in names & seen:
            imported_sources.setdefault(name, set()).add(owner.path)
        if {'overload','char','byte','system'}.intersection(names) or 'overload' in owner.keys:
            continue
        available = 0 if module.public(position) else module.boundary
        for name, candidates in char_headers(owner).items():
            if name not in seen:
                continue
            public_headers = {index for index,_,_ in candidates if owner.public(index)}
            if len(public_headers) == 1 and public_headers == {
                index for index in owner.declarations if owner.public(index) and owner.keys[index] == name
            }:
                latest = imported_calls.get(name, available)
                imported_calls[name] = min(available, latest)
    if not headers and not imported_calls:
        return empty

    def unsupported(_index,_reason):
        raise ValueError

    try:
        scopes = ScalarScopes(module,{'char':'char'},unsupported)
    except ValueError:
        return empty
    if {'char','byte','system'} & (imported | scopes.names.keys()):
        return empty
    functions = char_signatures(module,scopes,imported,headers)
    formal_uses, scalar_arguments, edits, literals, elements = empty
    visible_calls = {name: position for name, position in imported_calls.items()
                     if len(imported_sources[name]) == 1 and name not in scopes.names}
    for name,(header,parameter,(first,last)) in functions.items():
        references = {i for i in range(first+1,last) if keys[i]==keys[parameter]}
        if references & inside_with:
            continue
        formal_uses.update(references)
        visible_calls[name] = header

    for i,key in enumerate(keys[1:-3],1):
        if (i in inside_with or key not in visible_calls or keys[i+1]!='(' or i<=visible_calls[key]
                or keys[i-1] not in ('begin',';','then','else','do',':=')):
            continue
        scope = scopes.owners[i]
        if scope:
            first,last = scopes.bodies.get(scope,(0,0))
            if not first<i<last or any(bind.scope==scope for bind in scopes.names.get(key, ())):
                continue
        start = i+2
        parsed = ordinal(tokens,start)
        if parsed is not None:
            value,end = parsed
            if end<len(keys) and keys[end]==')':
                edits.append((tokens[start].start,tokens[start].end,f'System.AnsiChar({value})'))
                edits.extend((t.start,t.end,'') for t in tokens[start+1:end])
                literals.add(tokens[start].start)
            continue
        if keys[start+1]==')' and tokens[start].kind=='id':
            try: binding = scopes.resolve(start)
            except ValueError: continue
            if binding.kind=='char':
                scalar_arguments.add(start)
        elif (start+4<len(keys) and keys[start] in strings and '.' not in tokens[start].text
              and keys[start+1]=='[' and keys[start+3:start+5]==[']',')']
              and tokens[start+2].kind in ('id','number','hex')):
            edits.append((tokens[start].start,tokens[start].start,'System.AnsiChar('))
            edits.append((tokens[start+3].end,tokens[start+3].end,')'))
            if strings[keys[start]].character_array:
                elements.add(start)
    return formal_uses, scalar_arguments, edits, literals, elements
