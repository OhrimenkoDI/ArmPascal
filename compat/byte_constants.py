"""Ordinal literals in checked Byte arrays and record fields.

Each initializer must contain exactly the declared number of simple values.
No implicit encoding or padding. Routine-local initializers use checked declaration scopes.
"""
from .ascii import BYTE_STORE_END, BYTE_STORE_START, byte_store_value, ordinal, replacement
from .capacities import CapacityConstants
from .callback_project import Module


def lower_record_byte_literals(module, project):
    """Store literal bytes in a directly declared plain record's inline Byte array."""
    keys, tokens = module.keys, module.tokens
    candidates = []
    for i in range(1,len(keys)-8):
        if (keys[i-1] in ('begin',';','then','else','do') and tokens[i].kind=='id'
                and keys[i+1]=='.' and tokens[i+2].kind=='id'
                and keys[i+3]=='[' and keys[i+5:i+7]==[']',':=']
                and tokens[i+4].kind=='number'):
            parsed = ordinal(tokens,i+7)
            if parsed is not None and keys[parsed[1]:parsed[1]+1] in ([';'],['end'],['else']):
                candidates.append((i,parsed))
    if not candidates or {'with','object','class'}.intersection(keys):
        return [],set()

    from .ascii import builtin_byte
    from .record_members import inline_byte_array_bounds, ordinary_record_field

    if not builtin_byte(module,project):
        return [],set()

    edits, handled = [],set()
    for i,(value,stop) in candidates:
        bounds = inline_byte_array_bounds(ordinary_record_field(module,i,keys[i+2],'byte'))
        offset = keys[i+4]
        if (bounds is None or not offset.isascii() or not offset.isdecimal()
                or len(offset)>5 or not bounds[0]<=int(offset)<=bounds[1]):
            continue
        edits.extend(replacement(tokens,i+7,value,stop))
        handled.add(tokens[i+7].start)
    return edits,handled


def lower_record_byte_comparisons(module, project):
    """Convert literals only after proving the inline record element is a Byte."""
    from .ascii import byte_sum_scope
    from .record_members import allowed_members

    keys, tokens = module.keys, module.tokens
    starts = {'if','while','until','(',':=','and','or'}
    ends = {')','then','do','and','or',';','end','else'}
    candidates = []
    for i in range(1,len(tokens)-7):
        if (keys[i-1] not in starts or tokens[i].kind!='id' or keys[i+1]!='.'
                or tokens[i+2].kind!='id' or keys[i+3]!='[' or keys[i+5]!=']'
                or keys[i+6] not in ('=','<>')):
            continue
        parsed = ordinal(tokens,i+7)
        if parsed is not None and parsed[1]<len(tokens) and keys[parsed[1]] in ends:
            candidates.append((i,parsed))
    if not candidates:
        return [],set()

    resolved = byte_sum_scope(module,project)
    if resolved is None:
        return [],set()
    scopes, with_ranges = resolved
    fields, literals = {},{}
    for i,(value,stop) in candidates:
        if any(start<=i<=end for start,end in with_ranges):
            continue
        index = keys[i+4]
        if index.isascii() and index.isdecimal() and len(index)<=5:
            offset = int(index)
        else:
            if tokens[i+4].kind!='id':
                continue
            try:
                if scopes.resolve(i+4).kind!='byte':
                    continue
            except ValueError:
                continue
            offset = None
        field = tokens[i+2].start
        fields[field] = offset
        literals[field] = (i+7,value,stop)

    edits, handled = [],set()
    if not fields:
        return edits,handled
    verified = allowed_members(tokens,module.path,project,inline_byte_fields=fields)
    for field in sorted(verified & fields.keys()):
        first,value,stop = literals[field]
        edits.extend(replacement(tokens,first,value,stop))
        handled.add(tokens[first].start)
    return edits,handled


def named_byte_array_range(module, scopes, position, imports):
    """Resolve writable storage declared with a named, explicitly ranged Byte array."""
    from .record_members import has_storage_modifier
    from .scoped_aliases import declared_names

    keys = module.keys
    scope = scopes.owners[position]
    bindings = scopes.names.get(keys[position],())
    local = [binding for binding in bindings if scope and binding.scope==scope]
    visible = local or [binding for binding in bindings if binding.scope==0]
    if len(visible)!=1 or visible[0].storage not in ('local','module','var-parameter'):
        return None
    declaration = visible[0].declaration
    if declaration>=position or has_storage_modifier(module,declaration):
        return None
    colon = declaration+1
    while keys[colon:colon+1]==[',']:
        colon += 2
    if keys[colon:colon+1]!=[':'] or keys[colon+2:colon+3] not in ([')'],[';']):
        return None
    name = keys[colon+1]
    local = [binding.declaration for binding in scopes.names.get(name,())
             if binding.scope in (0,scope)]
    if local:
        if len(local)!=1 or local[0]>=declaration:
            return None
        owner, type_index = module, local[0]
    else:
        owners = [owner for owner,names,available in imports.values() if available<=declaration and name in names]
        if len(owners)!=1:
            return None
        owner, = owners
        indices = [i for i in declared_names(owner) if owner.keys[i]==name and owner.public(i)]
        if len(indices)!=1:
            return None
        type_index, = indices
    return declared_byte_array_bounds(owner, type_index)


def declared_byte_array_bounds(owner, type_index):
    """Return the inclusive bounds of a direct named Byte array declaration."""
    shape = owner.keys
    section = next((key for key in reversed(shape[:type_index])
                    if key in ('type','const','var','begin','procedure','function')),None)
    if section!='type' or shape[type_index+1:type_index+4]!=['=','array','[']:
        return None
    first = type_index+4
    close = next((i for i in range(first,len(shape)) if shape[i] in (']',';')),len(shape))
    if shape[close:close+4]!=[']','of','byte',';']:
        return None
    separators = [i for i in range(first,close) if shape[i]=='..']
    if len(separators)!=1:
        return None
    separator, = separators
    constants = CapacityConstants(owner.tokens)
    try:
        lower = constants.expression(first,separator)
        upper = constants.expression(separator+1,close)
    except ValueError:
        return None
    return (lower,upper) if lower<=upper else None


def sizeof_upper_floor(constants, start, end):
    """Prove a minimum array upper bound without guessing backend record layout."""
    keys = constants.keys
    if (keys[start:start+2]!=['sizeof','('] or end-start<6
            or constants.tokens[start+2].kind!='id' or keys[start+3:start+5]!=[')','+']):
        raise ValueError('array bound needs SizeOf(name) plus a constant offset')
    # SizeOf contributes a nonnegative amount. The backend evaluates the full
    # Pascal bound, including the layout and alignment of the operand.
    return constants.expression(start+5,end)


def lower_array_byte_literals(module, project, fixed_byte_owner=None):
    """Lower literal byte stores and comparisons in explicitly ranged arrays."""
    from .char_value_parameters import arithmetic_index
    from .sbit_calls import argument_spans

    keys, tokens = module.keys, module.tokens
    candidates = []
    for i in range(1,len(keys)-5):
        if tokens[i].kind!='id' or keys[i+1]!='[':
            continue
        close = i+3
        word_sum = (fixed_byte_owner is not None and keys[i]=='headmainvar' and i+7<len(keys)
                    and tokens[i+2].kind=='id' and keys[i+3]=='+'
                    and tokens[i+4].kind in ('number','hex') and keys[i+5]==']')
        index_expression = None
        cast_word = False
        if word_sum:
            close = i+5
        elif keys[i+2:i+4]==['word','(']:
            operands = argument_spans(keys,i+3)
            if len(operands)!=1:
                continue
            first,end = operands[0]
            if keys[end+1:end+2]!=[']'] or not arithmetic_index(tokens[first:end]):
                continue
            close = end+1
            index_expression = first,end
            cast_word = True
        elif keys[close]!=']' or tokens[i+2].kind not in ('id','number','hex'):
            close = next((j for j in range(i+3,len(keys)) if keys[j] in (']',';')),len(keys))
            if keys[close:close+1]!=[']'] or not arithmetic_index(tokens[i+2:close]):
                continue
            index_expression = i+2,close
        if close+2>=len(keys):
            continue
        op = keys[close+1]
        store = op==':=' and keys[i-1] in BYTE_STORE_START
        compare = (not word_sum and index_expression is None and tokens[i+2].kind in ('number','hex')
                   and op in ('=','<>') and keys[i-1] in ('(','if','while','until','and','or'))
        if not (store or compare):
            continue
        rhs = close+2
        parsed = ordinal(tokens,rhs)
        compare_ends = (')','then','do','and','or',';','end','else')
        if parsed is None:
            continue
        _,after = parsed
        literal_sum = store and keys[after:after+1]==['+'] and byte_store_value(keys,after)
        if (store and not literal_sum and keys[after:after+1]==['+'] and after+3<len(keys)
                and tokens[after+1].kind=='id' and keys[after+2]=='['):
            end = next((j for j in range(after+3,len(keys)) if keys[j] in (']',';')),len(keys))
            literal_sum = (keys[end:end+1]==[']'] and end+1<len(keys) and keys[end+1] in BYTE_STORE_END
                           and arithmetic_index(tokens[after+3:end]))
        ends = BYTE_STORE_END if store else compare_ends
        if literal_sum or (after<len(keys) and keys[after] in ends):
            candidates.append((i,rhs,parsed,store,word_sum,index_expression,cast_word,literal_sum))
    if not candidates or {'with','object','class'}.intersection(keys):
        return [],set()

    from .aero15t_dtcm import array_views
    from .const_pointers import enum_declarations
    from .ram_scopes import ScalarScopes
    from .scoped_aliases import declared_names
    from .sbit_bindings import public_names

    protected = {'byte','system'}
    declared = {keys[i] for i in declared_names(module) | enum_declarations(module)}
    if module.name in protected or declared & protected:
        return [],set()
    imports = {}
    for dependency, position in module.imports:
        owners = [owner for owner in getattr(project,'modules',()) if owner.is_unit and owner.name==dependency]
        if len(owners)!=1 or protected.intersection(public_names(owners[0])):
            return [],set()
        owner, = owners
        available = module.boundary if module.is_unit and not module.public(position) else 0
        imports[dependency] = owner,public_names(owner),min(available,imports.get(dependency,(None,None,available))[2])

    def unsupported(_index,_reason):
        raise ValueError

    try:
        scopes = ScalarScopes(module,{kind:kind for kind in ('byte','word','short','integer','longint','dword','longword')},unsupported)
    except ValueError:
        return [],set()
    edits,handled = [],set()
    constants_by_owner, imported_scopes = {},{}
    local_constants = CapacityConstants(tokens)
    def ordinal_index(index):
        try:
            local_constants.expression(index,index+1)
        except ValueError:
            try: scopes.resolve(index)
            except ValueError: return False
        return True

    for i,rhs,(value,stop),store,word_sum,index_expression,cast_word,literal_sum in candidates:
        if store and not word_sum and (bounds := named_byte_array_range(module,scopes,i,imports)) is not None:
            lower,upper = bounds
            if index_expression:
                first,end = index_expression
                if (cast_word and ('word' in declared
                    or any(available<=i and 'word' in names for _,names,available in imports.values()))):
                    continue
                if any(tokens[j].kind=='id' and not ordinal_index(j) for j in range(first,end)):
                    continue
                try:
                    offset = local_constants.expression(first,end)
                    if cast_word:
                        offset &= 0xFFFF
                except ValueError:
                    offset = None
            else:
                try: offset = local_constants.expression(i+2,i+3)
                except ValueError:
                    if not ordinal_index(i+2):
                        continue
                    offset = None
            if offset is not None and not lower<=offset<=upper:
                continue
            edits.extend(replacement(tokens,rhs,value,stop))
            handled.add(tokens[rhs].start)
            continue
        if literal_sum or index_expression is not None:
            continue
        name = keys[i]
        source = module
        scope = scopes.owners[i]
        candidates_in_scope = scopes.names.get(name,())
        local = [entry for entry in candidates_in_scope if scope and entry.scope==scope]
        bindings = local or [entry for entry in candidates_in_scope if entry.scope==0]
        if not bindings and name not in declared:
            owners = [owner for owner,names,available in imports.values() if available<=i and name in names]
            if len(owners)!=1:
                continue
            source, = owners
            if store and (source.path!=fixed_byte_owner or name!='headmainvar'):
                continue
            if source.name not in imported_scopes:
                source_names = declared_names(source) | enum_declarations(source)
                dependencies = [[owner for owner in project.modules if owner.is_unit and owner.name==dep]
                                for dep,_ in source.imports]
                if (source.name in protected or any(source.keys[j] in protected for j in source_names)
                        or any(len(owners)!=1 or public_names(owners[0]) & protected for owners in dependencies)):
                    continue
                try:
                    imported_scopes[source.name] = ScalarScopes(source,{},unsupported)
                except ValueError:
                    continue
            bindings = imported_scopes[source.name].names.get(name,())
        if len(bindings)!=1:
            continue
        binding, = bindings
        declaration = binding.declaration
        visible = declaration<i if source is module else source.public(declaration)
        shape = source.keys
        storage = ('local','module') if source is module else ('module',)
        if binding.storage not in storage or not visible or shape[declaration+1:declaration+4]!=[':','array','[']:
            continue
        first = declaration+4
        close = next((j for j in range(first,len(shape)) if shape[j] in (']',';')),len(shape))
        if shape[close:close+4]!=[']','of','byte',';']:
            continue
        fixed_view = (source.path==fixed_byte_owner and source.name=='umainvar' and name=='headmainvar'
                      and any(semicolon==close+3 for semicolon,_ in array_views(source)))
        if not fixed_view and (word_sum or shape[close+4:close+5] in (['absolute'],['volatile'],['sfr'],['far'],['external'])):
            continue
        separators = [j for j in range(first,close) if shape[j]=='..']
        if len(separators)!=1:
            continue
        imported = {}
        bound_names = ({keys[j] for j in range(first,close) if tokens[j].kind=='id'}-declared
                       if source is module else set())
        for name in bound_names:
            owners = [owner for owner,names,available in imports.values() if available<=declaration and name in names]
            if len(owners)!=1:
                continue
            owner, = owners
            if owner.name not in constants_by_owner:
                constants_by_owner[owner.name] = CapacityConstants(owner.tokens)
            constants = constants_by_owner[owner.name]
            entries = constants.definitions.get(name,())
            if len(entries)!=1 or name in constants.shadowed:
                continue
            position = entries[0][0]
            if (not owner.public(position) or owner.keys[position+1]!='=' or owner.keys[position+3]!=';'
                    or owner.tokens[position+2].kind not in ('number','hex')):
                continue
            try:
                imported[name] = constants.expression(position+2,position+3)
            except ValueError:
                continue
        constants = CapacityConstants(source.tokens,imported=imported)
        separator,=separators
        try:
            lo = constants.expression(first,separator)
            try:
                hi = constants.expression(separator+1,close)
            except ValueError:
                if (not store or source is not module or word_sum or module.name=='sizeof'
                        or 'sizeof' in declared
                        or any(available<=declaration and 'sizeof' in names
                               for _,names,available in imports.values())):
                    continue
                hi = sizeof_upper_floor(constants,separator+1,close)
            if word_sum:
                index = scopes.resolve(i+2)
                offset = local_constants.expression(i+4,i+5)
            else:
                offset = local_constants.expression(i+2,i+3)
        except ValueError:
            continue
        if word_sum:
            if (index.kind!='word' or not 0<=offset<=65535 or 'word' in declared
                    or any(available<=i and 'word' in names for _,names,available in imports.values())):
                continue
            edits.extend(((tokens[i+2].start,tokens[i+2].start,'System.Word('),
                          (tokens[i+4].end,tokens[i+4].end,')')))
        elif not lo<=offset<=hi:
            continue
        edits.extend(replacement(tokens,rhs,value,stop))
        handled.add(tokens[rhs].start)
    return edits,handled


def lower_scalar_byte_literals(module, project):
    """Lower ASCII assignments and comparisons for directly bound Byte variables."""
    keys, tokens = module.keys, module.tokens
    relations = {'=','<>','<','>','<=','>='}
    condition_start = {'if','while','until','(','not','and','or',':='}
    condition_end = {')','then','do','and','or',';','end','else'}
    candidates = []
    for i in range(1,len(keys)-2):
        if tokens[i].kind!='id' or (keys[i+2]!='#' and tokens[i+2].kind!='literal'):
            continue
        op = keys[i+1]
        store = op==':=' and keys[i-1] in BYTE_STORE_START
        compare = op in relations and keys[i-1] in condition_start
        if not (store or compare):
            continue
        parsed = ordinal(tokens,i+2)
        if parsed is None:
            continue
        _, stop = parsed
        if (store and byte_store_value(keys,stop)
                or compare and stop<len(keys) and keys[stop] in condition_end):
            candidates.append((i,parsed))
    if not candidates or {'with','object','class','label'}.intersection(keys):
        return [],set()

    from .const_pointers import enum_declarations
    from .ram_scopes import ScalarScopes
    from .record_members import has_storage_modifier
    from .scoped_aliases import declared_names
    from .sbit_bindings import public_names

    protected = {'byte','system'}
    declared = {keys[i] for i in declared_names(module) | enum_declarations(module)}
    if module.name in protected or declared & protected:
        return [],set()
    for dependency,_ in module.imports:
        owners = [owner for owner in getattr(project,'modules',()) if owner.is_unit and owner.name==dependency]
        if len(owners)!=1 or protected.intersection(public_names(owners[0])):
            return [],set()

    def unsupported(*_):
        raise ValueError

    try:
        scopes = ScalarScopes(module,{'byte':'byte'},unsupported)
    except ValueError:
        return [],set()
    edits, handled = [],set()
    for i,(value,stop) in candidates:
        try:
            binding = scopes.resolve(i)
        except ValueError:
            continue
        if has_storage_modifier(module,binding.declaration):
            continue
        edits.extend(replacement(tokens,i+2,value,stop))
        handled.add(tokens[i+2].start)
    return edits,handled


def lower_byte_constants(tokens,path,project=None,*,char_constants=None,fixed_byte_owner=None):
    from .frontend import CompatibilityError
    from .ram_scopes import ScalarScopes
    from .strings import declaration_names
    # Only values already checked in the module's declaration scope may cross
    # this boundary. Do not infer named Char values from unrelated units.
    char_constants=char_constants or {}
    keys=[t.text.lower() for t in tokens];constants=CapacityConstants(tokens)
    module=Module(tokens,path);declared={keys[n] for n in module.declarations}
    for i,k in enumerate(keys):
        if k==':':declared.update(keys[n] for n in declaration_names(tokens,i))
    primitive_known='byte' not in declared
    for dependency,_ in module.imports:
        matches=[m for m in getattr(project,'modules',[]) if m.name==dependency and m.is_unit]
        if len(matches)!=1:primitive_known=False;continue
        owner=matches[0]
        if any(owner.keys[n]=='byte' and owner.public(n) for n in owner.declarations):primitive_known=False
    edits=[];handled=set();section=None;module_scope=True;record_depth=0
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP001',message)

    def unsupported_scope(*_):
        raise ValueError

    scopes = None
    checked_scopes = False
    for i,key in enumerate(keys):
        if key=='record':record_depth+=1
        elif record_depth and key=='end':record_depth-=1
        if key=='implementation':module_scope=True;section=None
        elif key in ('function','procedure','operator','begin'):module_scope=False;section=None
        if key in ('const','var','type'):section=key
        if record_depth or section!='const':continue
        if (key!='array' or i<2 or keys[i-1]!=':' or tokens[i-2].kind!='id'
                or i<3 or keys[i-3] not in ('const',';') or keys[i+1:i+2]!=['[']):continue
        close=next((j for j in range(i+2,len(keys)) if keys[j] in (']',';')),len(keys))
        if keys[close:close+5]!=[']','of','byte','=','(']:continue
        end=next((j for j in range(close+5,len(keys)) if keys[j]==';'),len(keys))
        named_chars = char_constants if module_scope else {}
        if not any(t.kind=='literal' or t.text=='#' or t.kind=='id' and t.text.lower() in named_chars for t in tokens[close+5:end]):continue
        if not module_scope:
            if not checked_scopes:
                checked_scopes = True
                try:
                    scopes = ScalarScopes(module,{},unsupported_scope)
                except ValueError:
                    pass
            if scopes is None:
                continue
            body = scopes.bodies.get(scopes.owners[i])
            if body is None or i>=body[0]:
                continue
        if not primitive_known:fail(i,'Byte initializer type is shadowed or its imported scope is unknown')
        if end==len(keys) or keys[end-1]!=')':fail(i,'Byte array constant requires one flat initializer')
        try:
            if '..' in keys[i+2:close]:
                dots=keys.index('..',i+2,close)
                lo=constants.expression(i+2,dots);hi=constants.expression(dots+1,close)
                count=hi-lo+1
            else:count,_=constants.string_capacity(i)
            if not 1<=count<=65534:raise ValueError('Byte array constant capacity must be 1..65534')
        except ValueError as exc:fail(i,'Byte array constant requires a bounded capacity or nonnegative range: '+str(exc))
        pos=close+5;values=[];local_edits=[];local_handled=set()
        while pos<end-1:
            token=tokens[pos];parsed=ordinal(tokens,pos)
            if parsed is not None:
                value,stop=parsed
                local_edits.extend(replacement(tokens,pos,value,stop));local_handled.add(token.start)
            elif token.kind=='id' and keys[pos] in named_chars:
                declaration,value=named_chars[keys[pos]]
                if declaration>=tokens[i-2].start:fail(pos,'Char constant must precede its Byte-array use')
                if not 0<=value<=255:fail(pos,'Named Char initializer must be 0..255')
                stop=pos+1
                local_edits.append((token.start,token.end,f'System.Byte({value})'))
            elif token.kind in ('number','hex'):
                try:value=int(token.text[1:],16) if token.text.startswith('$') else int(token.text,16 if token.kind=='hex' else 10)
                except ValueError:fail(pos,'Byte array constant requires literal byte values')
                if not 0<=value<=255:fail(pos,'Byte initializer value must be 0..255')
                stop=pos+1
            else:fail(pos,'Byte array constant supports single ASCII characters, #0..#255, numeric bytes and checked preceding local Char constants')
            values.append(value)
            if stop==end-1:pos=stop;break
            if keys[stop]!=',':fail(stop,'Byte initializer expressions and concatenation are not supported')
            pos=stop+1
            if pos==end-1:fail(stop,'Trailing comma in Byte initializer is not supported')
        if len(values)!=count:fail(i,'Byte initializer count must exactly match its declared range')
        edits.extend(local_edits);handled.update(local_handled)
    record_edits, record_literals = lower_record_byte_literals(module,project)
    comparison_edits, comparison_literals = lower_record_byte_comparisons(module,project)
    record_edits.extend(comparison_edits)
    record_literals.update(comparison_literals)
    array_edits, array_literals = lower_array_byte_literals(module,project,fixed_byte_owner)
    scalar_edits, scalar_literals = lower_scalar_byte_literals(module,project)
    return edits+record_edits+array_edits+scalar_edits,handled | record_literals | array_literals | scalar_literals
