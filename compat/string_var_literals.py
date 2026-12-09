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


def header(module, index):
    signatures = (
        ('function', ('function', None, '(', None, ':', 'byte', ';', 'var', None, ',', None, ':', 'string', ')', ':', 'boolean', ';'), 7, 1),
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


def unsupported(_index,_reason):
    raise ValueError


def wrapper(name, callee, kind, size):
    buffer = f'var Buffer: array[0..{size}] of System.Byte; '
    copy = 'begin MikroStringAssignLiteral(Buffer, Literal); '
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


def lower_var_string_literals(module, project, strings):
    keys,tokens = module.keys,module.tokens
    candidates = []
    for i in range(1,len(keys)-2):
        if (tokens[i].kind!='id' or keys[i+1]!='('
                or keys[i-1] not in ('begin',';','then','else','do','if',':=')):
            continue
        spans = argument_spans(keys,i+1)
        if len(spans) in (1,3) and any(end==start+1 and tokens[start].kind=='literal' for start,end in spans[:2]):
            candidates.append((i,spans))
    if not candidates or any(key in ('class','object','label','overload') for key in keys):
        return [],set()
    from .sbit_bindings import named_with_scopes, public_names
    with_scopes = named_with_scopes(module)
    if with_scopes is None:
        return [],set()
    candidates = [(i,spans) for i,spans in candidates
                  if not any(first<=i<=last for first,last in with_scopes)]
    if not candidates:
        return [],set()
    try:
        scopes = ScalarScopes(module,{'byte':'byte','word':'word','integer':'integer'},unsupported)
    except ValueError:
        return [],set()

    from .frontend import CompatibilityError

    units = {}
    for owner in getattr(project,'modules',()):
        if owner.is_unit:
            units.setdefault(owner.name,[]).append(owner)
    exports = {}
    for dependency,position in module.imports:
        owners = units.get(dependency,())
        if len(owners)!=1:
            return [],set()
        start = module.boundary if module.is_unit and not module.public(position) else 0
        exports[dependency] = owners[0], min(start,exports.get(dependency,(None,start))[1]), public_names(owners[0])
    placement = min(scopes.bodies)-1 if scopes.bodies else next((i for i,key in enumerate(keys) if key=='begin'),len(keys))
    source_scopes = {id(module):scopes}
    wrappers, edits, literals = {}, [], set()
    for i,spans in candidates:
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
        if kind == 'scanner':
            if owner is not module or len(spans)!=1 or keys[i-1] in (':=','if'):
                continue
        elif len(spans)!=3:
            continue
        first,last = spans[argument]
        if last!=first+1 or tokens[first].kind!='literal':
            continue
        try:
            value = constant_string(tokens[first:last])
        except ValueError:
            continue
        if kind != 'scanner' and len(value)<2:
            continue
        if kind == 'function':
            n,end = spans[0]
            other,stop = spans[2]
            count = keys[n]
            if (end!=n+1 or not count.isascii() or not count.isdecimal() or len(count)>3 or not 1<=int(count)<=len(value)
                    or stop!=other+1 or keys[other] not in strings or strings[keys[other]].readonly
                    or strings[keys[other]].character_array):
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
        if kind == 'scanner':
            builtins.update(('char','integer','string'))
        explicit_types = not (builtins & actual.names.keys()) and all(
            len(units.get(dependency,()))==1 and not (builtins & public_names(units[dependency][0]))
            for dependency,_ in owner.imports)
        verified = False
        if explicit_types and not {'absolute','goto','label','with'}.intersection(owner.keys[bodies[0]:body_end]):
            if kind == 'scanner':
                verified = single_string_scan(owner,actual,bodies[0],parameter,body_start,body_end,exports)
            else:
                bounded = verifier(owner,actual,bodies[0],parameter,body_start,body_end)
                verified = only_local_storage(owner.keys,owner.tokens,parameter,body_start,body_end,len(value),bounded)
        if not verified:
            raise CompatibilityError(module.path,tokens[first],'MP016','VAR string literal requires bounded accesses without address escape')
        binding = (name,len(value))
        if binding not in wrappers:
            wrappers[binding] = f'__APCStringLiteral{len(wrappers)}'
            edits.append((at,at,wrapper(wrappers[binding],tokens[i].text,kind,len(value))))
        edits.append((tokens[i].start,tokens[i].end,wrappers[binding]))
        literals.add(tokens[first].start)
    return edits,literals
