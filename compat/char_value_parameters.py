"""Resolve Char value parameters in local and directly imported functions."""

from dataclasses import dataclass

from .ascii import ordinal
from .ram_scopes import ScalarScopes


@dataclass(frozen=True)
class CharHeader:
    routine: int
    parameters: tuple[int,...]
    closing: int
    has_byte_output: bool = False
    single_predicate: bool = False

    @property
    def shape(self):
        return len(self.parameters), self.has_byte_output, self.single_predicate


def char_headers(module):
    keys, tokens = module.keys, module.tokens
    signatures = {}
    for i in range(len(keys)-9):
        if (keys[i]!='function' or tokens[i+1].kind!='id' or keys[i+2]!='('
                or tokens[i+3].kind!='id' or keys[i+4:i+6]!=[':','char']):
            continue
        if keys[i+6:i+10] in ([')',':','byte',';'], [')',':','longint',';']):
            header = CharHeader(i+1, (i+3,), i+9)
        elif keys[i+6:i+10]==[')',':','boolean',';']:
            header = CharHeader(i+1, (i+3,), i+9, single_predicate=True)
        elif (keys[i+6:i+8]==[';','var'] and i+14<len(keys) and tokens[i+8].kind=='id'
              and keys[i+9:i+15]==[':','byte',')',':','boolean',';']):
            header = CharHeader(i+1, (i+3,), i+14, has_byte_output=True)
        else:
            parameters = [i+3]
            end = i+6
            while (end+3<len(keys) and keys[end]==';' and tokens[end+1].kind=='id'
                   and keys[end+2:end+4]==[':','char']):
                parameters.append(end+1)
                end += 4
            if len(parameters)<2 or keys[end:end+4]!=[')',':','boolean',';']:
                continue
            header = CharHeader(i+1, tuple(parameters), end+3)
        signatures.setdefault(keys[i+1],[]).append(header)
    return signatures


def char_signatures(module, scopes, imports, signatures):
    keys = module.keys
    verified = {}
    for name, headers in signatures.items():
        declared = {binding.declaration for binding in scopes.names.get(name,())}
        if name in imports or declared != {header.routine for header in headers}:
            continue
        if len(headers)==1 and headers[0].routine in scopes.bodies:
            body_header = headers[0]
        elif len(headers)==2 and module.public(headers[0].routine) and headers[1].routine in scopes.bodies:
            body_header = headers[1]
        else:
            continue
        if any(header.shape!=body_header.shape for header in headers):
            continue
        scope = body_header.routine
        for parameter in body_header.parameters:
            names = [bind for bind in scopes.names.get(keys[parameter],()) if bind.scope==scope]
            if len(names)!=1 or names[0].kind!='char' or names[0].storage!='value-parameter':
                break
        else:
            verified[name] = (headers[0].closing, body_header, scopes.bodies[scope])
    return verified


def arithmetic_index(tokens):
    operand = True
    for token in tokens:
        if operand and token.kind in ('id', 'number', 'hex'):
            operand = False
        elif operand and token.text in ('(', '+', '-'):
            continue
        elif not operand and token.text == ')':
            continue
        elif not operand and token.text in ('+', '-', '*'):
            operand = True
        else:
            return False
    return not operand


def local_char_values(module, project, strings):
    keys,tokens = module.keys,module.tokens
    empty = (set(),set(),[],set(),set())
    headers = char_headers(module)
    if not headers and (not module.imports or ('char' not in keys and not strings)):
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
            public_headers = [header for header in candidates if owner.public(header.routine)]
            if len(public_headers)!=1:
                continue
            header, = public_headers
            if {header.routine}=={j for j in owner.declarations if owner.public(j) and owner.keys[j]==name}:
                latest,_=imported_calls.get(name,(available,header.shape))
                imported_calls[name]=(min(available,latest),header.shape)
    if not headers and not imported_calls:
        return empty

    def unsupported(_index,_reason):
        raise ValueError

    try:
        scopes = ScalarScopes(module,{'byte':'byte','char':'char'},unsupported)
    except ValueError:
        return empty
    if {'char','byte','system'} & (imported | scopes.names.keys()):
        return empty
    functions = char_signatures(module,scopes,imported,headers)
    formal_uses, handled_uses, edits, literals, elements = empty
    visible_calls = {name: position for name, position in imported_calls.items()
                     if len(imported_sources[name]) == 1 and name not in scopes.names}
    for name,(closing,header,(first,last)) in functions.items():
        names = {keys[parameter] for parameter in header.parameters}
        references = {i for i in range(first+1,last) if keys[i] in names}
        if references & inside_with:
            continue
        formal_uses.update(references)
        for i in sorted(references):
            if (i<3 or keys[i-3] not in ('begin',';','then','else','do',':','repeat')
                    or keys[i-1]!=':=' or keys[i+1] not in (';','end','else','until')):
                continue
            try:
                destination = scopes.resolve(i-2)
            except ValueError:
                continue
            if destination.kind=='byte' and destination.storage in ('local','module','var-parameter'):
                token = tokens[i]
                edits.append((token.start,token.end,f'System.Byte({token.text})'))
                handled_uses.add(i)
        visible_calls[name] = closing,header.shape

    def lower_argument(start,stop,byte_output,single_predicate,record_element):
        parsed = ordinal(tokens,start)
        if parsed is not None:
            value,end = parsed
            if end==stop:
                edits.append((tokens[start].start,tokens[start].end,f'System.AnsiChar({value})'))
                edits.extend((t.start,t.end,'') for t in tokens[start+1:end])
                literals.add(tokens[start].start)
            return
        if stop==start+1 and tokens[start].kind=='id':
            try: binding = scopes.resolve(start)
            except ValueError: return
            if binding.kind=='char':
                handled_uses.add(start)
        elif (keys[start] in strings and (record_element or '.' not in tokens[start].text)
              and keys[start+1:start+2]==['['] and keys[stop-1]==']'):
            index = tokens[start+2:stop-1]
            simple = len(index)==1 and index[0].kind in ('id','number','hex')
            arithmetic = ((byte_output or single_predicate) and not strings[keys[start]].character_array
                          and arithmetic_index(index))
            if not (simple or arithmetic):
                return
            edits.append((tokens[start].start,tokens[start].start,'System.AnsiChar('))
            edits.append((tokens[stop-1].end,tokens[stop-1].end,')'))
            if strings[keys[start]].character_array:
                elements.add(start)

    from .sbit_calls import argument_spans

    statement_context = {'begin',';','then','else','do',':=','if','not','and','or'}
    arithmetic_context = {'+','-','*','/','div','mod'}
    for i,key in enumerate(keys[1:-3],1):
        if i in inside_with or key not in visible_calls or keys[i+1]!='(':
            continue
        visible,(char_count,byte_output,single_predicate)=visible_calls[key]
        record_element = char_count == 1 and not byte_output
        numeric = record_element and not single_predicate
        if keys[i-1] not in statement_context and not (numeric and keys[i-1] in arithmetic_context):
            continue
        if i<=visible:
            continue
        scope = scopes.owners[i]
        if scope:
            first,last = scopes.bodies.get(scope,(0,0))
            if not first<i<last or any(bind.scope==scope for bind in scopes.names.get(key, ())):
                continue
        operands=argument_spans(keys,i+1)
        if len(operands)!=char_count+byte_output:
            continue
        if byte_output:
            output,after=operands[-1]
            if after!=output+1 or tokens[output].kind!='id':
                continue
        for start,stop in operands[:char_count]:
            lower_argument(start,stop,byte_output,single_predicate,record_element)
    return formal_uses, handled_uses, edits, literals, elements
