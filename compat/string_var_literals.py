"""Writable temporary literals for proven legacy VAR string calls."""

from .ascii import ordinal
from .literals import constant_string
from .ram_scopes import ScalarScopes
from .sbit_calls import argument_spans


def matches_header(module, index, expected):
    start = index-1
    return 0<=start<=len(module.keys)-len(expected) and all(
        module.tokens[j].kind=='id' if key is None else module.keys[j]==key
        for j,key in enumerate(expected,start))


PREFIX_VALUE_TYPES = {'byte':'System.Byte', 'word':'System.Word', 'dword':'System.LongWord',
                      'longint':'System.LongInt', 'real':'System.Single', 'boolean':'System.Boolean'}


def header(module, index):
    prefix = ('procedure', None, '(', 'var', None, ':', 'string', ';')
    if matches_header(module,index,prefix+(None,':',None,')',';')):
        kind = module.keys[index+9]
        if kind in PREFIX_VALUE_TYPES:
            return f'read-prefix-value-{kind}',index+3,0
    if matches_header(module,index,prefix+('var',None,':',None,')',';')):
        kind = module.keys[index+10]
        if kind!='string':
            return f'read-prefix-var-{kind}',index+3,0
    signatures = (
        ('function', ('function', None, '(', None, ':', 'byte', ';', 'var', None, ',', None, ':', 'string', ')', ':', 'boolean', ';'), 7, 1),
        ('equality', ('function', None, '(', 'var', None, ',', None, ':', 'string', ')', ':', 'boolean', ';'), 3, 0),
        ('procedure', ('procedure', None, '(', 'var', None, ':', 'string', ';', None, ':', '^', 'byte', ';', None, ':', 'dword', ')', ';'), 3, 0),
        ('scanner', ('procedure', None, '(', 'var', None, ':', 'string', ')', ';'), 3, 0),
    )
    for kind, expected, parameter, argument in signatures:
        if matches_header(module,index,expected):
            return kind, index+parameter, argument
    return None


def char_sink_header(module, index):
    pattern = ('function', None, '(', None, ':', 'char', ')', ':', 'byte', ';')
    return ('char-value',) if matches_header(module,index,pattern) else None


def local_counter(scopes, routine, name, kind):
    bindings = [binding for binding in scopes.names.get(name,()) if binding.scope==routine]
    return len(bindings)==1 and (bindings[0].kind,bindings[0].storage)==(kind,'local')


def compare_indices(owner, scopes, routine, parameter, first, last):
    keys = owner.keys
    count = keys[routine+2]
    other = keys[routine+9]
    bounded, loop_counts = set(), set()
    # The caller supplies 1 <= Count <= capacity. The comparison loop
    # initializes its counter and does not change it inside the body.
    for i in range(first+1,last):
        if keys[i]!='for':
            continue
        index = keys[i+1]
        loop = ['for',index,':=','0','to',count,'-','1','do','result',':=','result','and','(',
                parameter,'[',index,']','=',other,'[',index,']',')']
        if (keys[i:i+len(loop)]==loop and keys[i+len(loop):i+len(loop)+1] in ([';'],['end'])
                and local_counter(scopes,routine,index,'byte')):
            bounded.add(i+16)
            loop_counts.add(i+5)
    for i in range(first+1,last):
        if keys[i]==count and i not in loop_counts:
            # The other permitted uses read Count as an index, so the
            # original bound survives throughout the call.
            if keys[i-1:i+2]!=['[',count,']']:
                return set()
            bounded.add(i)
    return bounded


def terminated_indices(owner, scopes, routine, parameter, first, last):
    keys = owner.keys
    if any(keys[i]==parameter and keys[i+1]=='[' and keys[i+4:i+5]==[':='] for i in range(first+1,last)):
        return set()
    bounded = set()
    for i in range(first+1,last):
        index = keys[i]
        condition = [index,':=','0',';','while',parameter,'[',index,']']
        if (keys[i-1] not in ('begin',';') or keys[i:i+len(condition)]!=condition
                or not local_counter(scopes,routine,index,'word')):
            continue
        start = i+len(condition)
        if keys[start:start+2]==['<>','0']:
            start += 2
        if keys[start:start+2]!=['do','begin']:
            continue
        end = next((j for j in range(start+2,last) if keys[j] in ('begin','case','repeat','for','while','if','end')),last)
        if end==last or keys[end]!='end' or keys[end-5:end]!=['inc','(',index,')',';']:
            continue
        # The buffer still has its terminator. Each iteration reads this
        # same element and advances exactly once after a nonzero test.
        uses = [j for j in range(start+2,end-5) if keys[j]==index]
        if all(keys[j-2:j+2]==[parameter,'[',index,']'] for j in uses):
            bounded.update([i+7,*uses])
    return bounded


def only_local_storage(keys, tokens, parameter, first, last, capacity, bounded):
    parentheses = []
    for i in range(first+1,last):
        key = keys[i]
        if key == '(':
            previous = keys[i-1]
            parentheses.append(previous in ('@','^',')',']') or (tokens[i-1].kind=='id' and previous not in
                               ('if','while','until','not','and','or','xor','then','else','do')))
        elif key == ')':
            if not parentheses:
                return False
            parentheses.pop()
        elif key == parameter:
            if keys[i-2:i]==['length','('] and keys[i+1]==')' and keys[i-3]!='.':
                continue
            if (any(parentheses) or keys[i-1] in ('.','@','^') or keys[i+1]!='[' or keys[i+3]!=']'
                    or tokens[i+2].kind not in ('id','number','hex')):
                return False
            if tokens[i+2].kind in ('number','hex'):
                index = keys[i+2]
                try:
                    offset = int(index[1:],16) if index.startswith('$') else int(index,16 if index.startswith('0x') else 10)
                except ValueError:
                    return False
                if offset > capacity:
                    return False
            elif i+2 not in bounded:
                return False
    return True


def readonly_prefix(owner, scopes, routine, parameter, first, last, capacity, strings):
    keys,tokens = owner.keys,owner.tokens
    uses = [i for i in range(first+1,last) if keys[i]==parameter]
    for i in uses:
        destination = i-2
        if (destination<=first or keys[i-1]!=':=' or tokens[destination].kind!='id'
                or keys[destination-1] not in ('begin',';','then','else','do')):
            return False
        storage = strings.get(keys[destination])
        bindings = scopes.names.get(keys[destination],())
        local = [entry for entry in bindings if entry.scope==routine]
        visible = local or [entry for entry in bindings if not entry.scope]
        if (storage is None or storage.capacity is None or storage.character_array or storage.readonly
                or len(visible)!=1 or visible[0].storage not in ('module','local')
                or visible[0].declaration>=destination
                or keys[visible[0].declaration+1:visible[0].declaration+4]!=[':','string','[']):
            return False
        stop = next((j for j in range(i+1,last) if keys[j] in (';','else','end')),last)
        size = capacity
        if stop>i+1:
            if keys[i+1]!='+':
                return False
            try:
                size += len(constant_string(tokens[i+2:stop],allow_single_code=True))
            except ValueError:
                return False
        if size>storage.capacity:
            return False
    return bool(uses)


def unsupported(_index,_reason):
    raise ValueError


def wrapper(name, callee, kind, size):
    buffer = f'var Buffer: array[0..{size}] of System.Byte; '
    copy = 'begin MikroStringAssignLiteral(Buffer, Literal); '
    if kind.startswith('read-prefix-'):
        mode, value_type = kind.removeprefix('read-prefix-').split('-',1)
        if mode=='value':
            parameter = f'Value: {PREFIX_VALUE_TYPES[value_type]}'
        else:
            parameter = f'var Value: {value_type}'
        return (f'procedure {name}(const Literal: System.ShortString; {parameter}); '
                +buffer+copy+f'{callee}(Buffer, Value); end; ')
    if kind == 'concat-prefix':
        return (f'function {name}(Count: System.Byte; const Source: array of System.Byte; '
                'const Suffix: System.ShortString; var Text: array of System.Byte): System.LongBool; '
                +buffer+'begin if Count >= System.Length(Buffer) then System.Halt(201); '
                'if Count >= System.Length(Text) then System.Halt(201); '
                'System.FillChar(Buffer, System.SizeOf(Buffer), 0); '
                'MikroStrings.__APCConcat(Buffer, [MikroStrings.__APCConcatSource(Source), '
                'MikroStrings.__APCConcatLiteral(@Suffix[1], System.Length(Suffix))]); '
                f'Result := {callee}(Count, Buffer, Text); end; ')
    if kind == 'function':
        return (f'function {name}(Count: System.Byte; const Literal: System.ShortString; '
                'var Text: array of System.Byte): System.LongBool; '
                +buffer+copy+f'Result := {callee}(Count, Buffer, Text); end; ')
    if kind == 'scanner':
        return (f'procedure {name}(const Literal: System.ShortString); '
                +buffer+copy+f'{callee}(Buffer); end; ')
    return (f'procedure {name}(const Literal: System.ShortString; Payload: System.PByte; Count: System.LongWord); '
            +buffer+copy+f'{callee}(Buffer, Payload, Count); end; ')


def local_callee(module, scopes, name, call, signature_at=header):
    bindings = scopes.names[name]
    caller = scopes.owners[call]
    if caller and any(binding.scope==caller for binding in bindings):
        return None
    declarations = [binding.declaration for binding in bindings if binding.scope==0]
    definitions = [index for index in declarations if index in scopes.bodies]
    if len(definitions)!=1 or len(declarations)>2:
        return None
    routine = definitions[0]
    signature = signature_at(module,routine)
    if signature is None:
        return None
    for index in declarations:
        if index==routine:
            continue
        previous = signature_at(module,index)
        if not module.public(index) or previous is None or previous[0]!=signature[0]:
            return None
    # Private procedures are visible to generated code after their complete
    # body. A recursive or earlier call cannot use that insertion point.
    end = scopes.bodies[routine][1]+1
    return (routine,end) if end<call and scopes.owners[call]!=routine else None


def single_string_scan(owner, scopes, routine, parameter, first, last, imports):
    keys = owner.keys
    # The counter starts at zero and grows by one only after a nonzero byte.
    # The value argument cannot expose the temporary buffer to the sink.
    call = first+14
    if call>=last:
        return False
    index, sink = keys[first+1], keys[call]
    prefix = ['begin',index,':=','0',';','while',parameter,'[',index,']','>','0','do','begin',
              sink,'(',parameter,'[',index,']',')',';','inc','(',index,')',';','end',';',sink,'(']
    suffix = first+len(prefix)
    if suffix>=last or keys[first:suffix]!=prefix or not local_counter(scopes,routine,index,'integer'):
        return False
    literal = ordinal(owner.tokens,suffix)
    if literal is None or keys[literal[1]:last+1]!=[')',';','end']:
        return False
    if any(sink in names for _,_,names in imports.values()) or sink not in scopes.names:
        return False
    return local_callee(owner,scopes,sink,call,char_sink_header) is not None


def concat_candidate(module, spans, strings):
    if len(spans)!=3:
        return False
    first,last=spans[1]
    keys,tokens=module.keys,module.tokens
    return (last==first+3 and keys[first] in strings and keys[first+1]=='+'
            and tokens[first+2].kind=='literal' and not strings[keys[first]].character_array
            and strings[keys[first]].capacity is not None)


def lower_var_string_literals(module, project, strings):
    from .capacities import CapacityConstants

    keys,tokens = module.keys,module.tokens
    constants = None
    candidates = []
    for i in range(1,len(keys)-2):
        if (tokens[i].kind!='id' or keys[i+1]!='('
                or keys[i-1] not in ('begin',';','then','else','do','if',':=','and','or','not','(')):
            continue
        spans = argument_spans(keys,i+1)
        plain=len(spans) in (1,2,3) and any(end==start+1 and tokens[start].kind=='literal' for start,end in spans[:2])
        concat=concat_candidate(module,spans,strings)
        if plain or concat:
            candidates.append((i,spans,concat))
    if not candidates or any(key in ('class','object','label','overload') for key in keys):
        return [],set(),set()
    from .sbit_bindings import named_with_scopes, public_names
    with_scopes = named_with_scopes(module)
    if with_scopes is None:
        return [],set(),set()
    candidates = [(i,spans,concat) for i,spans,concat in candidates
                  if not any(first<=i<=last for first,last in with_scopes)]
    if not candidates:
        return [],set(),set()
    try:
        scopes = ScalarScopes(module,{'byte':'byte','word':'word','integer':'integer'},unsupported)
    except ValueError:
        return [],set(),set()

    from .frontend import CompatibilityError

    units = {}
    for owner in getattr(project,'modules',()):
        if owner.is_unit:
            units.setdefault(owner.name,[]).append(owner)
    exports = {}
    for dependency,position in module.imports:
        owners = units.get(dependency,())
        if len(owners)!=1:
            return [],set(),set()
        start = module.boundary if module.is_unit and not module.public(position) else 0
        exports[dependency] = owners[0], min(start,exports.get(dependency,(None,start))[1]), public_names(owners[0])
    placement = min(scopes.bodies)-1 if scopes.bodies else next((i for i,key in enumerate(keys) if key=='begin'),len(keys))
    source_scopes = {id(module):scopes}
    wrappers, edits, literals, consumed = {}, [], set(), set()
    for i,spans,concat in candidates:
        name = keys[i]
        owners = [owner for owner,start,names in exports.values() if name in names and start<=i]
        if i<placement:
            continue
        if name in scopes.names:
            local = None if owners else local_callee(module,scopes,name,i)
            if local is None:
                continue
            owner, declaration, at = module, local[0], tokens[local[1]].end
        else:
            if len(owners)!=1:
                continue
            owner = owners[0]
            public = {j for j in owner.declarations if owner.public(j) and owner.keys[j]==name}
            if len(public)!=1:
                continue
            declaration, at = next(iter(public)), tokens[placement].start
        signature = header(owner,declaration)
        if signature is None:
            continue
        kind,_,argument = signature
        if kind not in ('function','equality') and keys[i-1] in ('and','or','not','('):
            continue
        prefix_consumer = kind.startswith('read-prefix-')
        if prefix_consumer:
            if owner is not module or len(spans)!=2 or keys[i-1] in (':=','if'):
                continue
        elif kind == 'scanner':
            if owner is not module or len(spans)!=1 or keys[i-1] in (':=','if'):
                continue
        elif kind=='equality':
            if len(spans)!=2:
                continue
            other,stop=spans[1]
            if stop!=other+1 or keys[other] not in strings or strings[keys[other]].character_array:
                continue
        elif len(spans)!=3:
            continue
        first,last = spans[argument]
        if concat and kind!='function':
            continue
        literal=first+2 if concat else first
        if last!=literal+1 or tokens[literal].kind!='literal':
            continue
        try:
            value = constant_string(tokens[literal:last])
        except ValueError:
            continue
        capacity=strings[keys[first]].capacity+len(value) if concat else len(value)
        if capacity>255 or (concat and not value) or (not concat and kind in ('function','procedure') and capacity<2):
            continue
        if kind == 'function':
            n,end = spans[0]
            other,stop = spans[2]
            if constants is None:
                constants=CapacityConstants(tokens)
            try:
                count=constants.expression(n,end)
            except ValueError:
                continue
            if (not 1<=count<=capacity or stop!=other+1 or keys[other] not in strings
                    or strings[keys[other]].readonly or strings[keys[other]].character_array):
                continue
            other_capacity=strings[keys[other]].capacity
            if concat and other_capacity is not None and count>other_capacity:
                continue
        owner_id = id(owner)
        if owner_id not in source_scopes:
            try: source_scopes[owner_id] = ScalarScopes(owner,{'byte':'byte','word':'word'},unsupported)
            except ValueError: source_scopes[owner_id] = None
        actual = source_scopes[owner_id]
        bodies = [] if actual is None else [j for j in actual.bodies if owner.keys[j]==name]
        if len(bodies)!=1 or (body_header:=header(owner,bodies[0])) is None or body_header[0]!=kind:
            raise CompatibilityError(module.path,tokens[first],'MP016','VAR string literal requires one inspectable matching procedure body')
        body_start,body_end = actual.bodies[bodies[0]]
        parameter = owner.keys[body_header[1]]
        verifier = compare_indices if kind=='function' else terminated_indices
        builtins = {'byte','word','inc'}
        if prefix_consumer:
            builtins.update(('system','string'))
            if kind.startswith('read-prefix-value-'):
                builtins.add(kind.removeprefix('read-prefix-value-'))
        elif kind == 'scanner':
            builtins.update(('char','integer','string'))
        elif kind=='equality':
            builtins.update(('strcmp','string'))
        explicit_types = not (builtins & actual.names.keys()) and all(
            len(units.get(dependency,()))==1 and not (builtins & public_names(units[dependency][0]))
            for dependency,_ in owner.imports)
        verified = False
        if explicit_types and not {'absolute','goto','label','with'}.intersection(owner.keys[bodies[0]:body_end]):
            if prefix_consumer:
                verified = readonly_prefix(owner,actual,bodies[0],parameter,body_start,body_end,capacity,strings)
            elif kind == 'scanner':
                verified = single_string_scan(owner,actual,bodies[0],parameter,body_start,body_end,exports)
            elif kind=='equality':
                other_parameter=owner.keys[body_header[1]+2]
                expression=['begin','result',':=','(','strcmp','(',parameter,',',other_parameter,')','=','0',')']
                suffix=owner.keys[body_start+len(expression):body_end+1]
                verified=(owner.keys[body_start:body_start+len(expression)]==expression
                          and suffix in (['end'],[';','end']))
            else:
                bounded = verifier(owner,actual,bodies[0],parameter,body_start,body_end)
                verified = only_local_storage(owner.keys,owner.tokens,parameter,body_start,body_end,capacity,bounded)
                if verified and concat:
                    body_keys=owner.keys
                    other_parameter=body_keys[body_header[1]+2]
                    other_indices={j+5 for j in bounded
                        if body_keys[j+2:j+5]==['=',other_parameter,'['] and body_keys[j]==body_keys[j+5]}
                    verified=only_local_storage(body_keys,owner.tokens,other_parameter,
                                                body_start,body_end,count,other_indices)
        if not verified:
            raise CompatibilityError(module.path,tokens[first],'MP016','VAR string literal requires bounded accesses without address escape')
        if kind=='equality':
            edits.append((tokens[i].start,tokens[i].end,'MikroStrings.__APCStringEqualsLiteral'))
            literals.add(tokens[literal].start)
            consumed.add(other)
            continue
        wrapper_kind='concat-prefix' if concat else kind
        binding = (name,wrapper_kind,capacity)
        if binding not in wrappers:
            wrappers[binding] = f'__APCStringLiteral{len(wrappers)}'
            edits.append((at,at,wrapper(wrappers[binding],tokens[i].text,wrapper_kind,capacity)))
        edits.append((tokens[i].start,tokens[i].end,wrappers[binding]))
        literals.add(tokens[literal].start)
        if concat:
            edits.append((tokens[first+1].start,tokens[first+1].end,','))
            consumed.add(first)
    return edits,literals,consumed



def fixed_literal_header(module, index, aliases, *, boolean_function=False):
    """One Word value followed by named fixed-string VAR parameters."""
    keys, tokens = module.keys, module.tokens
    routine = 'function' if boolean_function else 'procedure'
    ending = [')',':','boolean',';'] if boolean_function else [')',';']
    if not matches_header(module,index,(routine,None,'(',None,':','word',';','var')):
        return None
    position = index+6
    buffers = []
    while keys[position:position+1]==['var']:
        position += 1
        first = position
        while position<len(tokens) and tokens[position].kind=='id':
            position += 1
            if keys[position:position+1]!=[',']:
                break
            position += 1
        if position==first or position+1>=len(keys) or keys[position]!=':':
            return None
        type_at = position+1
        capacity = aliases.get(keys[type_at])
        if capacity is None or not 1<=capacity<=255:
            return None
        buffers.extend((tokens[type_at].text,capacity) for _ in range(first,position,2))
        position = type_at+1
        if keys[position:position+len(ending)]==ending:
            return tuple(buffers) if 2<=len(buffers)<=8 else None
        if keys[position:position+1]!=[';']:
            return None
        position += 1
    return None


def fixed_literal_wrapper(name, callee, buffers):
    arguments = []
    declarations = []
    assignments = []
    literal_parameters = []
    for index,(kind,_) in enumerate(buffers,1):
        temporary = f'__APCStringBuffer{index}'
        literal = f'__APCStringValue{index}'
        arguments.append(temporary)
        literal_parameters.append(literal)
        declarations.append(f'{temporary}: {kind};')
        assignments.append(f'System.FillChar({temporary}, System.SizeOf({temporary}), 0); '
                           f'MikroStrings.MikroStringAssignLiteral({temporary}, {literal});')
    return (f'\nprocedure {name}(__APCStringKey: System.Word; const {", ".join(literal_parameters)}: System.ShortString);\n'
            f'var {" ".join(declarations)}\nbegin\n  '
            +'\n  '.join(assignments)+f'\n  {callee}(__APCStringKey, {", ".join(arguments)});\nend;\n')


def lower_fixed_var_literal_calls(module, project, aliases):
    """Materialize separate writable fixed-size temporaries for literals at a local call."""
    from .frontend import CompatibilityError
    from .sbit_bindings import named_with_scopes, public_names

    keys,tokens = module.keys,module.tokens
    procedures = {index+1:buffers for index,key in enumerate(keys)
                  if key=='procedure' and (buffers:=fixed_literal_header(module,index+1,aliases)) is not None}
    if not procedures or {'class','object','label','overload'}.intersection(keys):
        return [],set()
    names = {keys[index] for index in procedures}
    with_scopes = named_with_scopes(module)
    if with_scopes is None:
        return [],set()
    try:
        scopes = ScalarScopes(module,{},unsupported)
    except ValueError:
        return [],set()
    if {'word','system','mikrostrings'}.intersection(scopes.names):
        return [],set()
    for dependency,_ in module.imports:
        sources = [owner for owner in getattr(project,'modules',()) if owner.is_unit and owner.name==dependency]
        if len(sources)!=1 or {'word','system','mikrostrings'}.intersection(public_names(sources[0])):
            return [],set()
        names -= public_names(sources[0])

    def signature_at(_module,index):
        buffers = procedures.get(index)
        if buffers is not None:
            return (tuple((kind.casefold(),capacity) for kind,capacity in buffers),)
        return None

    wrappers, edits, literals = {},[],set()
    for call in range(1,len(keys)-2):
        name = keys[call]
        if (name not in names or keys[call+1]!='('
                or keys[call-1] not in ('begin',';','then','else','do','repeat',':')):
            continue
        if any(start<=call<=end for start,end in with_scopes):
            continue
        spans = argument_spans(keys,call+1)
        if len(spans)<3 or not all(end==first+1 and tokens[first].kind=='literal' for first,end in spans[1:]):
            continue
        binding = local_callee(module,scopes,name,call,signature_at)
        if binding is None:
            continue
        routine, insertion = binding
        buffers = procedures[routine]
        if len(spans)!=len(buffers)+1:
            continue
        for (first,end),(_,capacity) in zip(spans[1:],buffers):
            try:
                value = constant_string(tokens[first:end])
            except ValueError as exc:
                raise CompatibilityError(module.path,tokens[first],'MP016',str(exc)) from exc
            if len(value)>capacity:
                raise CompatibilityError(module.path,tokens[first],'MP016',
                                         f'VAR string literal has {len(value)} bytes, but capacity is {capacity}')
            literals.add(tokens[first].start)
        if routine not in wrappers:
            wrapper_name = f'__APCStringFixedLiteral{len(wrappers)}'
            wrappers[routine] = wrapper_name
            boundary = tokens[insertion].end
            edits.append((boundary,boundary,fixed_literal_wrapper(wrapper_name,tokens[routine].text,buffers)))
        edits.append((tokens[call].start,tokens[call].end,wrappers[routine]))
    return edits,literals
