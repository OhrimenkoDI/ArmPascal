"""Direct legacy Char buffers, with explicit guards on scalar element semantics."""
from .capacities import CapacityConstants


def char_arrays(tokens):
    keys=[t.text.lower() for t in tokens]
    constants=CapacityConstants(tokens)
    found={}
    for i,key in enumerate(keys):
        if key!='array':continue
        of=next((j for j in range(i+1,len(tokens)) if keys[j] in ('of',';','end')),len(tokens))
        if of+1>=len(tokens) or keys[of:of+2]!=['of','char']:continue
        try:
            lower=0
            dots=next((j for j in range(i+2,of) if keys[j]=='..'),None)
            if dots is not None:
                close=of-1
                if keys[i+1]!='[' or keys[close]!=']':raise ValueError('Unclosed Char range')
                lower=constants.expression(i+2,dots)
                upper=constants.expression(dots+1,close)
                if upper<lower:raise ValueError('Descending Char range')
                capacity=upper-lower+1
                if capacity>65534:raise ValueError('Char capacity exceeds 65534')
            else:capacity,close=constants.string_capacity(i)
            if close+1!=of:capacity=None
        except ValueError:capacity=None;lower=None
        found[i]=(capacity,of+1,lower)
    return found


def char_alias_candidates(tokens):
    keys=[t.text.lower() for t in tokens];positions=char_arrays(tokens)
    result=[]
    for i in range(2,len(tokens)-2):
        if keys[i]!='=' or tokens[i-1].kind!='id' or keys[i-2] not in ('type',';'):continue
        end=next((j for j in range(i+1,len(tokens)) if keys[j]==';'),len(tokens))
        if i+1 in positions:
            capacity,close,lower=positions[i+1]
            descriptor=(capacity,lower) if capacity is not None and close==end-1 else None
            result.append((i-1,i+1,end,descriptor,None))
        elif end==i+2 and tokens[i+1].kind=='id':
            result.append((i-1,i+1,end,None,keys[i+1]))
    return result


def resolve_char_aliases(token_sets,initial=()):
    candidates=[(tokens[n].text.lower(),descriptor,parent) for tokens in token_sets
                for n,start,end,descriptor,parent in char_alias_candidates(tokens)]
    candidates += [(name,descriptor,None) for name,descriptor in dict(initial).items()]
    names={name for name,descriptor,parent in candidates if parent is None}
    while True:
        expanded=names|{name for name,descriptor,parent in candidates if parent in names}
        if expanded==names:break
        names=expanded
    values={name:set() for name in names}
    for name,descriptor,parent in candidates:
        if name in names and parent is None:values[name].add(descriptor)
        elif name in names and parent not in names:values[name].add(None)
    while True:
        changed=False
        for name,descriptor,parent in candidates:
            if name not in names or parent not in names:continue
            merged=values[name]|values[parent]
            if merged!=values[name]:values[name]=merged;changed=True
        if not changed:break
    return {name:next(iter(value)) if len(value)==1 else None for name,value in values.items()}


def validate_index(tokens,index):
    keys=[t.text.lower() for t in tokens]
    if index+3>=len(tokens) or tokens[index+2].kind not in ('id','number','hex') or keys[index+3]!=']':
        raise ValueError('Char buffer indexing requires one simple index')
    end=index+3
    # Explicit BYTE(...) retains the caller's requested ordinal conversion.
    if index>=2 and keys[index-2:index]==['byte','('] and end+1<len(tokens) and keys[end+1]==')':
        return
    if end+3<len(tokens) and keys[end+1]==':=' and keys[end+3] in (';','end','else'):
        value=tokens[end+2]
        if value.kind in ('number','hex'):
            number=int(value.text[1:] if value.text.startswith('$') else value.text[2:],16) if value.kind=='hex' else int(value.text)
            if 0<=number<=255:return
    raise ValueError('Char buffer elements support only BYTE(buffer[index]) reads and constant byte stores; implicit Char arithmetic is unverified')


def simple_char_cast(tokens,start,end):
    """Admit an explicit Char cast with an unambiguous scalar or digit expression."""
    keys=[t.text.lower() for t in tokens]
    if start+3>=end or keys[start:start+2]!=['char','('] or keys[end-1]!=')':return False
    inner=tokens[start+2:end-1]
    if len(inner)==1:return inner[0].kind in ('id','number','hex')
    if (len(inner)==4 and inner[0].kind=='id' and inner[1].text=='[' and
            inner[2].kind in ('id','number','hex') and inner[3].text==']'):
        return True
    if len(inner)<6 or [token.text.casefold() for token in inner[:2]]!=['byte','(']:
        return False
    from .ascii import ordinal
    base = ordinal(inner,2)
    if base is None or base[1]!=3 or inner[3].text!=')':
        return False
    def scalar(operand):
        if len(operand)==1:
            return operand[0].kind in ('id','number','hex')
        return (len(operand)==4 and operand[0].kind=='id' and operand[1].text=='['
                and operand[2].kind in ('id','number','hex') and operand[3].text==']')
    if inner[4].text not in ('+','-'):
        return False
    operators=[i for i in range(5,len(inner)) if inner[i].text in ('+','-')]
    if len(operators)>1:
        return False
    boundaries=[4,*operators,len(inner)]
    return all(scalar(inner[a+1:b]) for a,b in zip(boundaries,boundaries[1:]))



def casted_element_stores(tokens,variables):
    """Keep the explicit Char conversion, then store its ordinal in byte storage."""
    keys=[t.text.lower() for t in tokens];edits=[];allowed=set()
    for i,key in enumerate(keys):
        if key not in variables or not variables[key].character_array:continue
        if i+6>=len(tokens) or keys[i+1]!='[' or keys[i+3:i+5]!=[']',':=']:continue
        if tokens[i+2].kind not in ('id','number','hex'):continue
        end=next((j for j in range(i+5,len(tokens)) if keys[j] in (';','end','else')),len(tokens))
        if not simple_char_cast(tokens,i+5,end):continue
        edits.extend([(tokens[i+5].start,tokens[i+5].start,'System.Byte('),
                      (tokens[end-1].end,tokens[end-1].end,')')])
        allowed.add(i)
    return edits,allowed


def index_in_bounds(token, storage):
    if token.kind=='id':
        return True
    key = token.text.lower()
    if token.kind=='hex':
        index = int(key[1:] if key.startswith('$') else key[2:],16)
    elif token.kind=='number' and key.isascii() and key.isdecimal() and len(key)<=10:
        index = int(key)
    else:
        return False
    return index>=storage.lower_bound and (storage.capacity is None or index<=storage.lower_bound+storage.capacity)


def direct_ordinal_pointer_kind(module, scopes, index):
    keys = module.keys
    scope = scopes.owners[index]
    bindings = scopes.names.get(keys[index],())
    local = [binding for binding in bindings if scope and binding.scope==scope]
    visible = local or [binding for binding in bindings if binding.scope==0]
    if len(visible)!=1 or visible[0].declaration>=index or visible[0].storage not in ('local','module','value-parameter'):
        return None
    colon = visible[0].declaration+1
    while keys[colon:colon+1]==[',']:
        colon += 2
    if keys[colon:colon+2]!=[':','^'] or keys[colon+3:colon+4] not in ([')'],[';']):
        return None
    kind = keys[colon+2]
    return kind if kind in ('byte','char') else None


def direct_byte_pointer(module, scopes, index):
    return direct_ordinal_pointer_kind(module,scopes,index)=='byte'


def direct_char_buffer_pointer_stores(tokens, variables, module, project):
    """Store a buffer element through a typed pointer or a literal through a Char pointer."""
    from .ascii import ordinal
    from .ram_scopes import ScalarScopes

    keys = module.keys
    edits, literals, allowed = [], set(), set()
    if any(key in ('with','class','object') for key in keys):
        return edits,literals,allowed
    statements = (';','end','else')
    candidates = []
    for i in range(4,len(keys)-1):
        if (tokens[i-3].kind!='id' or keys[i-4] not in ('begin',';','then','else','do')
                or keys[i-2:i]!=['^',':=']):
            continue
        storage = variables.get(keys[i])
        if (storage is not None and storage.character_array and keys[i+1:i+2]==['[']
                and keys[i+3:i+4]==[']'] and i+4<len(keys) and keys[i+4] in statements
                and index_in_bounds(tokens[i+2],storage)):
            candidates.append((i,None))
        elif (parsed := ordinal(tokens,i)) is not None and parsed[1]<len(keys) and keys[parsed[1]] in statements:
            candidates.append((i,parsed))
    if not candidates:
        return edits,literals,allowed

    def unsupported(_index,_reason):
        raise ValueError

    try:
        scopes = ScalarScopes(module,{},unsupported)
    except ValueError:
        return edits,literals,allowed
    from .sbit_bindings import public_names
    protected = {'char','system'}
    owners = [owner for owner in getattr(project,'modules',()) if owner.is_unit
              and any(owner.name==dep for dep,_ in module.imports)]
    checked_char = (protected.isdisjoint(scopes.names) and module.name not in protected
                    and all(sum(owner.name==dep for owner in owners)==1 for dep,_ in module.imports)
                    and all(protected.isdisjoint(public_names(owner)) for owner in owners))
    for i, parsed in candidates:
        kind = direct_ordinal_pointer_kind(module,scopes,i-3)
        if kind == 'byte' and parsed is None:
            allowed.add(i)
        elif kind == 'char' and checked_char:
            if parsed is None:
                edits.extend(((tokens[i].start,tokens[i].start,'System.AnsiChar('),
                              (tokens[i+3].end,tokens[i+3].end,')')))
                allowed.add(i)
            else:
                value,end = parsed
                edits.append((tokens[i].start,tokens[i].end,f'System.AnsiChar({value})'))
                edits.extend((token.start,token.end,'') for token in tokens[i+1:end])
                literals.add(tokens[i].start)
    return edits,literals,allowed


def checked_memcpy_char_sources(module, variables, project):
    """Allow a bounded memcpy from an ordinary Char array into a DWord array."""
    from .const_pointers import enum_declarations
    from .ram_scopes import ScalarScopes
    from .sbit_bindings import public_names
    from .scoped_aliases import declared_names

    keys = module.keys
    tokens = module.tokens
    candidates = []
    for i in range(1, len(keys)-16):
        if (keys[i] != 'memcpy' or keys[i-1] not in ('begin',';','then','else','do')
                or keys[i+1:i+3] != ['(','@'] or keys[i+4] != '['
                or keys[i+6:i+9] != [']',',','@'] or keys[i+10] != '['
                or keys[i+12:i+14] != [']',',']):
            continue
        source = variables.get(keys[i+9])
        if (source is None or not source.character_array or source.capacity is None
                or any(tokens[i+offset].kind not in ('number','hex') for offset in (5,11,14))):
            continue
        stop = i+15
        if keys[stop] == '*' and tokens[stop+1].kind in ('number','hex'):
            stop += 2
        if keys[stop:stop+1] == [')'] and keys[stop+1:stop+2] in ([';'],['end'],['else']):
            candidates.append((i, stop, source))
    if not candidates or any(key in ('with','class','object') for key in keys):
        return set()

    protected = {'memcpy','char','dword','system'}
    if module.name in protected or any(
        keys[i] in protected for i in declared_names(module) | enum_declarations(module)
    ):
        return set()
    for dependency, _ in module.imports:
        owners = [unit for unit in getattr(project,'modules',()) if unit.is_unit and unit.name == dependency]
        if len(owners) != 1 or public_names(owners[0]) & protected:
            return set()

    def unsupported(_index, _reason):
        raise ValueError

    try:
        scopes = ScalarScopes(module, {}, unsupported)
    except ValueError:
        return set()
    constants = CapacityConstants(tokens)
    char_types = char_arrays(tokens)

    def array_type(index):
        bindings = scopes.names.get(keys[index], ())
        if len(bindings) != 1 or bindings[0].storage != 'module' or bindings[0].declaration >= index:
            return None
        start = bindings[0].declaration + 1
        if keys[start:start+3] == [':','array','[']:
            return start+1
        return None

    allowed = set()
    for i, stop, source in candidates:
        dest_type, src_type = array_type(i+3), array_type(i+9)
        if dest_type is None or src_type not in char_types:
            continue
        capacity, type_end, lower = char_types[src_type]
        if (capacity, lower) != (source.capacity, source.lower_bound) or keys[type_end+1:type_end+2] != [';']:
            continue
        end = next((j for j in range(dest_type+2, len(keys)) if keys[j] in (']',';')), len(keys))
        if keys[end:end+4] != [']','of','dword',';']:
            continue
        dots = next((j for j in range(dest_type+2,end) if keys[j] == '..'), None)
        if dots is None:
            continue
        try:
            dest_lower = constants.expression(dest_type+2, dots)
            dest_upper = constants.expression(dots+1, end)
            dest_index = constants.expression(i+5, i+6)
            src_index = constants.expression(i+11, i+12)
            count = constants.expression(i+14, i+15)
            if stop == i+17:
                count *= constants.expression(i+16, i+17)
        except ValueError:
            continue
        src_upper = lower + capacity - 1
        if (dest_lower <= dest_index <= dest_upper and lower <= src_index <= src_upper
                and count <= min(65535, 4*(dest_upper-dest_index+1), src_upper-src_index+1)):
            allowed.add(tokens[i+9].start)
    return allowed


def direct_record_byte_pointer_scope(module, project):
    from .const_pointers import enum_declarations
    from .scoped_aliases import declared_names
    from .sbit_bindings import public_names

    protected = {'byte','system'}
    if (module.name in protected or any(key in ('with','class','object','label') for key in module.keys)
            or any(module.keys[i] in protected for i in declared_names(module) | enum_declarations(module))):
        return False
    for dependency, _ in module.imports:
        owners = [unit for unit in getattr(project,'modules',()) if unit.is_unit and unit.name==dependency]
        if len(owners)!=1 or public_names(owners[0]) & protected:
            return False
    return True


def direct_char_buffer_stores(tokens, variables, module, project=None):
    """Store an ordinal, string element or verified Byte pointer dereference."""
    from .ascii import index_operand_types, ordinal, replacement
    from .ram_scopes import ScalarScopes

    keys = module.keys
    edits, literals, allowed = [], set(), set()
    index_types = None
    pointer_scopes = None
    record_pointer_scope = None
    end_statement = (';','end','else')
    verified_offsets = set('012345678')

    def unsupported(_index,_reason):
        raise ValueError

    for i,key in enumerate(keys[1:-5],1):
        storage = variables.get(key)
        if (storage is None or not storage.character_array or storage.readonly or keys[i+1]!='['
                or keys[i-1] not in ('begin',';','then','else','do')):
            continue
        end = i+3
        if keys[end]==']' and index_in_bounds(tokens[i+2],storage):
            wrapped = False
        elif keys[i+3]=='+' and keys[i+4] in verified_offsets and keys[i+5]==']':
            if index_types is None:
                index_types = index_operand_types(module)
            if 'word' in index_types or index_types.get(keys[i+2])!={'word'}:
                continue
            wrapped = True
            end = i+5
        else:
            continue
        if end+2>=len(keys) or keys[end+1]!=':=':
            continue
        start = end+2
        parsed = ordinal(tokens,start)
        if parsed is not None and parsed[1]<len(keys) and keys[parsed[1]] in end_statement:
            value,stop = parsed
            edits.extend(replacement(tokens,start,value,stop))
            literals.add(tokens[start].start)
        elif keys[start:start+2]==['byte','('] and start+2<len(keys):
            # byte_cast_literals already translates the explicit inner ordinal.
            cast = ordinal(tokens,start+2)
            if cast is None or cast[1]+1>=len(keys) or keys[cast[1]]!=')' or keys[cast[1]+1] not in end_statement:
                continue
        elif (not wrapped and start+2<len(keys) and tokens[start].kind=='id'
              and keys[start+1]=='^' and keys[start+2] in end_statement):
            if pointer_scopes is None:
                try: pointer_scopes = ScalarScopes(module,{},unsupported)
                except ValueError: pointer_scopes = False
            if not pointer_scopes or not direct_byte_pointer(module,pointer_scopes,start):
                continue
        elif (not wrapped and start+4<len(keys) and tokens[start].kind=='id'
              and keys[start+1]=='.' and tokens[start+2].kind=='id'
              and keys[start+3]=='^' and keys[start+4] in end_statement):
            from .record_members import ordinary_record_field

            if record_pointer_scope is None:
                record_pointer_scope = direct_record_byte_pointer_scope(module,project)
            if (not record_pointer_scope
                    or ordinary_record_field(module,start,keys[start+2],'byte')!=('other',('^','byte'))):
                continue
        else:
            source = variables.get(keys[start])
            if (source is None or start+4>=len(keys)
                    or keys[start+1]!='[' or keys[start+3]!=']' or keys[start+4] not in end_statement
                    or not index_in_bounds(tokens[start+2],source)):
                continue
            if source.character_array:
                allowed.add(start)
        if wrapped:
            edits.append((tokens[i+2].start,tokens[i+2].start,'System.Word('))
            edits.append((tokens[end-1].end,tokens[end-1].end,')'))
        allowed.add(i)
    return edits,literals,allowed
