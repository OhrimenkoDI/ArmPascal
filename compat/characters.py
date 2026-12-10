"""Preserve AnsiChar storage; explicitly encode literals and string byte stores.

Direct subtraction of an ASCII literal uses byte ordinals. Direct indexed
pointer reads retain the element type checked by the ARM backend.
"""
from .ascii import byte_store_value, ordinal


def lower_record_characters(tokens, path, project):
    from .record_members import allowed_members

    keys = [token.text.casefold() for token in tokens]
    statement_end = {';', 'end', 'else'}
    comparison_end = statement_end | {')','then','do','and','or'}
    relations = {'=','<>','<','>','<=','>='}
    candidates = {}
    for i in range(2, len(tokens)-1):
        if keys[i-1]!='.' or tokens[i].kind!='id':
            continue
        operator = keys[i+1]
        if i+2<len(tokens) and operator in relations | {':='}:
            parsed = ordinal(tokens,i+2)
            ends = statement_end if operator==':=' else comparison_end
            if parsed is not None and parsed[1]<len(tokens) and keys[parsed[1]] in ends:
                candidates[tokens[i].start] = (i+2, *parsed)
        elif operator in comparison_end:
            root = i
            while root>=2 and keys[root-1]=='.' and tokens[root-2].kind=='id':
                root -= 2
            if root>=2 and keys[root-1] in relations:
                for start in range(max(0,root-3),root-1):
                    parsed = ordinal(tokens,start)
                    if parsed is not None and parsed[1]==root-1:
                        candidates[tokens[i].start] = (start,*parsed)
                        break
    if not candidates:
        return [], set()
    verified = allowed_members(tokens, path, project, char_fields=candidates)
    edits, handled = [], set()
    for offset in sorted(verified):
        if offset not in candidates:
            continue
        first, value, stop = candidates[offset]
        edits.append((tokens[first].start, tokens[first].end, f'System.AnsiChar({value})'))
        edits.extend((token.start, token.end, '') for token in tokens[first+1:stop])
        handled.add(tokens[first].start)
    return edits, handled


def lower_imported_char_literals(tokens, path, project, handled_literals):
    """Use legacy Char literals with an unambiguous directly imported scalar."""
    from .ascii import BYTE_STORE_START
    from .callback_project import Module
    from .const_pointers import enum_declarations
    from .ram_scopes import ScalarScopes
    from .sbit_bindings import named_with_scopes, public_names
    from .sbits import imported_scalar

    if project is None:
        return [],set()
    keys = [token.text.casefold() for token in tokens]
    relations = {'=','<>','<','>','<=','>='}
    condition_start = {'if','while','until','(','not','and','or'}
    statement_end = {';','end','else','until'}
    condition_end = statement_end | {')','then','do','and','or'}
    candidates = []
    for i in range(1,len(tokens)-2):
        if tokens[i].kind!='id' or tokens[i+2].start in handled_literals:
            continue
        if keys[i+1]==':=' and keys[i-1] in BYTE_STORE_START:
            ends = statement_end
        elif keys[i+1] in relations and keys[i-1] in condition_start:
            ends = condition_end
        else:
            continue
        parsed = ordinal(tokens,i+2)
        if parsed is not None and parsed[1]<len(tokens) and keys[parsed[1]] in ends:
            candidates.append((i,parsed))
    if not candidates or 'uses' not in keys:
        return [],set()

    module = Module(tokens,path)
    protected = {'char','system'}
    imports = {}
    for dependency,position in module.imports:
        owners = [owner for owner in project.modules if owner.is_unit and owner.name==dependency]
        if len(owners)!=1:
            return [],set()
        owner, = owners
        names = public_names(owner)
        if names & protected:
            return [],set()
        available = module.boundary if module.is_unit and not module.public(position) else 0
        imports[dependency] = owner,names,min(available,imports.get(dependency,(None,None,available))[2])

    def unsupported(*_):
        raise ValueError

    try:
        scopes = ScalarScopes(module,{},unsupported)
    except ValueError:
        return [],set()
    enums = {keys[i] for i in enum_declarations(module)}
    if module.name in protected or protected & (scopes.names.keys() | enums):
        return [],set()
    ranges = named_with_scopes(module)
    if ranges is None:
        return [],set()

    edits,handled = [],set()
    bound_names = {}
    for i,(value,stop) in candidates:
        name,scope = keys[i],scopes.owners[i]
        if name in enums or any(binding.scope in (0,scope) for binding in scopes.names.get(name,())):
            continue
        if any(start<=i<=end for start,end in ranges):
            continue
        if scope:
            first,last = scopes.bodies.get(scope,(0,0))
            if not first<i<last:
                continue
        owners = [owner for owner,names,available in imports.values() if available<i and name in names]
        if len(owners)!=1:
            continue
        owner, = owners
        binding = owner.name,name
        if binding not in bound_names:
            bound_names[binding] = imported_scalar(owner,name,project,'char')
        if bound_names[binding] is None:
            continue
        first = tokens[i+2]
        edits.append((first.start,first.end,f'System.AnsiChar({value})'))
        edits.extend((token.start,token.end,'') for token in tokens[i+3:stop])
        handled.add(first.start)
    return edits,handled


def char_function_bodies(tokens):
    """Bounded bodies with an explicit Char result; never infer nested scopes."""
    keys=[t.text.lower() for t in tokens];result=[]
    for i,key in enumerate(keys):
        if key!='function' or i+1>=len(tokens) or tokens[i+1].kind!='id':continue
        depth=0;header=None
        for j in range(i+2,len(tokens)):
            if keys[j]=='(':depth+=1
            elif keys[j]==')':depth-=1
            elif keys[j]==';' and depth==0:header=j;break
        if header is None or keys[header-2:header]!=[':','char']:continue
        body=next((j for j in range(header+1,len(tokens)) if keys[j] in
                   ('begin','function','procedure','implementation','end','external','forward')),len(tokens))
        if body==len(tokens) or keys[body]!='begin':continue
        depth=1
        for end in range(body+1,len(tokens)):
            if keys[end] in ('function','procedure','asm','try','with','class','object'):break
            if keys[end] in ('begin','case'):depth+=1
            if keys[end]=='end':depth-=1
            if depth==0:
                result.append((body,end));break
    return result


def indexed_record_char_cast(tokens, start, stop):
    keys=[token.text.casefold() for token in tokens[start:stop]]
    if (len(keys) not in (12,14) or keys[:2]!=['char','('] or keys[-2:]!=[']',')']
            or keys[3]!='[' or keys[5:7]!=[']','.'] or keys[8]!='['):
        return False
    if tokens[start+2].kind!='id' or tokens[start+7].kind!='id':
        return False
    indices=(start+4,start+9)
    if len(keys)==14:
        if keys[10]!='+':
            return False
        indices+= (start+11,)
    return all(tokens[i].kind in ('id','number','hex') for i in indices)


def lower_characters(tokens,strings,path,module,project,handled_char_reads=()):
    from .frontend import CompatibilityError
    from .strings import declaration_names
    from .records import parameter_regions
    keys=[t.text.lower() for t in tokens]
    regions=parameter_regions(tokens)
    declarations=set();chars=set();other=set();record_depth=0
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP017',message)
    for i,key in enumerate(keys):
        if key=='record':record_depth+=1
        if key=='end' and record_depth:record_depth-=1
        if key!=':' or i+1>=len(tokens):continue
        names=declaration_names(tokens,i)
        if not names:continue
        is_char=(keys[i+1]=='char' and i+2<len(tokens) and keys[i+2]==';' and
                 not record_depth and not any(a<=i<b for a,b,var in regions) and
                 next((keys[k] for k in range(names[0]-1,-1,-1)
                       if keys[k] in ('var','const','type','begin','implementation','end','function','procedure')),None)=='var')
        if is_char:
            chars.update(keys[n] for n in names)
            declarations.update(names)
        else:other.update(keys[n] for n in names)
    from .char_value_parameters import local_char_values
    formal_uses,used,edits,handled,allowed_elements=local_char_values(module,project,strings)
    used.update(handled_char_reads)
    result_bodies=char_function_bodies(tokens)
    char_calls=None
    def is_char(i):return i in formal_uses or keys[i] in chars or (keys[i]=='result' and any(a<i<b for a,b in result_bodies))
    if not chars and not result_bodies and not formal_uses:return edits,handled,allowed_elements
    if chars & other:fail(next(i for i,k in enumerate(keys) if k in chars & other),'Char name has another declaration; scope is ambiguous')
    if any(k in ('class','object') for k in keys) or ((chars or result_bodies) and 'with' in keys):
        fail(next((i for i in range(len(keys)) if is_char(i)),result_bodies[0][0] if result_bodies else 0),
             'Char variables in WITH/object/class modules need a full scope checker')
    relations={'=','<>','<','>','<=','>='}
    ends={')','then','do','and','or',';','end','else'}
    starts={'(',':=','if','while','until','and','or'}
    def encode(start,value,end):
        edits.append((tokens[start].start,tokens[start].end,f'System.AnsiChar({value})'))
        edits.extend((t.start,t.end,'') for t in tokens[start+1:end])
        handled.add(tokens[start].start)
    byte_sum_available = None

    def unshadowed_byte_cast():
        from .const_pointers import enum_declarations
        from .scoped_aliases import declared_names
        from .sbit_bindings import public_names

        protected = {'byte', 'system'}
        if module.name in protected or any(
                keys[index] in protected for index in declared_names(module) | enum_declarations(module)):
            return False
        for dependency, _ in module.imports:
            owners = [owner for owner in getattr(project,'modules',())
                      if owner.is_unit and owner.name==dependency]
            if len(owners)!=1 or protected & public_names(owners[0]):
                return False
        return True

    def checked_buffer_element(first):
        from .chararrays import index_in_bounds

        storage = strings.get(keys[first])
        return (storage is not None and storage.character_array
                and keys[first+1:first+2]==['['] and keys[first+3:first+4]==[']']
                and index_in_bounds(tokens[first+2],storage))

    for i,key in enumerate(keys):
        if not is_char(i) or i in declarations or i in used:continue
        before=keys[i-1] if i else '';after=keys[i+1] if i+1<len(tokens) else ''
        if before=='.':fail(i,'Qualified Char variable access is not supported')
        if after==':=':
            stop=next((j for j in range(i+2,len(tokens)) if keys[j] in (';','end','else')),len(tokens))
            parsed=ordinal(tokens,i+2) if i+2<len(tokens) else None
            if parsed is not None and parsed[1]==stop:
                encode(i+2,*parsed);continue
            if parsed is not None:
                value, operator = parsed
                if keys[operator:operator+3]==['+','byte','('] and byte_store_value(keys,operator):
                    if byte_sum_available is None:
                        byte_sum_available = unshadowed_byte_cast()
                    if byte_sum_available:
                        first = tokens[i+2]
                        edits.append((first.start,first.end,f'System.AnsiChar(System.Byte({value}'))
                        edits.extend((token.start,token.end,'') for token in tokens[i+3:operator])
                        edits.append((tokens[stop-1].end,tokens[stop-1].end,'))'))
                        handled.add(first.start)
                        continue
            # Preserve type checking for a Char variable or function result. In
            # particular an imported Byte-returning routine is not silently cast.
            rhs=keys[i+2:stop]
            if (len(rhs)==4 and rhs[0] in strings and strings[rhs[0]].character_array and
                    rhs[1]=='[' and rhs[3]==']' and tokens[i+4].kind in ('id','number','hex')):
                edits.extend([(tokens[i+2].start,tokens[i+2].start,'System.AnsiChar('),
                              (tokens[stop-1].end,tokens[stop-1].end,')')])
                allowed_elements.add(i+2);continue
            if len(rhs) in (5,6) and tokens[i+2].kind=='id' and rhs[1:3]==['^','['] and rhs[-1]==']':
                index = tokens[i+5:stop-1]
                if (len(index)==1 and index[0].kind in ('id','number','hex')
                        or len(index)==2 and index[0].text in ('+','-') and index[1].kind in ('number','hex')):
                    # Keep the original value and let the backend check the pointer's element type.
                    continue
            from .chararrays import simple_char_cast
            if simple_char_cast(tokens,i+2,stop):
                if is_char(i+4):used.add(i+4)
                if keys[i+4] in strings and strings[keys[i+4]].character_array:
                    # The complete RHS is a single explicit cast, not arithmetic.
                    allowed_elements.add(i+4)
                continue
            if indexed_record_char_cast(tokens,i+2,stop):
                continue
            if len(rhs)>=4 and tokens[i+2].kind=='id' and rhs[1]=='(' and rhs[-1]==')':
                from .sbit_calls import argument_spans
                operands = argument_spans(keys,i+3)
                if operands and operands[-1][1]==stop-1:
                    if char_calls is None:
                        from .string_tail_char import StringTailChar
                        char_calls=StringTailChar(module,project,None)
                    if char_calls.local_char_function(rhs[0],i+2,len(operands)):
                        continue
            if (len(rhs)==1 and tokens[i+2].kind=='id') or (
                    len(rhs)==3 and tokens[i+2].kind=='id' and rhs[1:]==['(',')']):
                if is_char(i+2):used.add(i+2)
                continue
            fail(i,'Char assignment requires one literal, variable or no-argument function result')
        if i>=2 and keys[i-2] in ('byte','sizeof') and before=='(' and after==')':continue
        if (before == 'xor' and after in (';', 'end', 'else') and i >= 5
                and tokens[i-4].kind == 'id' and keys[i-4] == keys[i-2] and keys[i-3] == ':='
                and keys[i-5] in ('begin',';','then','else','do','repeat',':')):
            edits.append((tokens[i].start,tokens[i].end,f'System.Byte({tokens[i].text})'))
            continue
        if after == '-' and before in (':=', '(') and i+2 < len(tokens) and tokens[i+2].kind == 'literal':
            parsed = ordinal(tokens,i+2)
            if parsed is not None and parsed[1] < len(tokens) and keys[parsed[1]] in ends | {'+','-'}:
                value, stop = parsed
                edits.append((tokens[i].start,tokens[i].end,f'System.Ord({tokens[i].text})'))
                edits.append((tokens[i+2].start,tokens[stop-1].end,str(value)))
                handled.add(tokens[i+2].start)
                continue
        buffer = None
        if (after in relations and before in starts and i+6<len(keys)
                and keys[i+6] in ends and checked_buffer_element(i+2)):
            buffer = i+2
        if (before in relations and after in ends and i>=6 and keys[i-6] in starts
                and checked_buffer_element(i-5)):
            buffer = i-5
        if buffer is not None:
            edits.append((tokens[i].start,tokens[i].end,f'System.Byte({tokens[i].text})'))
            allowed_elements.add(buffer)
            continue
        if after in relations and before in starts:
            parsed=ordinal(tokens,i+2) if i+2<len(tokens) else None
            if parsed is not None and parsed[1]<len(tokens) and keys[parsed[1]] in ends:
                encode(i+2,*parsed);continue
            if i+3<len(tokens) and is_char(i+2) and keys[i+3] in ends:
                used.add(i+2);continue
        if before in relations and after in ends:
            found=False
            for start in [i-2,i-3]:
                if start<1:continue
                parsed=ordinal(tokens,start)
                if parsed is not None and parsed[1]==i-1 and keys[start-1] in starts:
                    encode(start,*parsed);found=True;break
            if found:continue
        if i>=5 and keys[i-1]==':=' and keys[i-2]==']' and keys[i-4]=='[' and keys[i-5] in strings and after in (';','end','else'):
            if tokens[i-3].kind in ('id','number','hex'):
                edits.append((tokens[i].start,tokens[i].end,'System.Byte('+tokens[i].text+')'))
                if strings[keys[i-5]].character_array:allowed_elements.add(i-5)
                continue
        fail(i,'Char use requires a literal comparison, byte/SizeOf read, or direct string-element store; arithmetic/addresses/calls are unverified')
    return edits,handled,allowed_elements
