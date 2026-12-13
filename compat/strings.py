"""Conservative storage lowering for simple legacy string variables/var parameters.

This is not a general Pascal type checker. Ambiguous names, unresolved fields,
value parameters and unrecognised whole-string operations fail closed.
"""
from dataclasses import dataclass
from .capacities import CapacityConstants


@dataclass
class StringVariable:
    capacity: int | None
    parameter: bool
    character_array: bool = False
    lower_bound: int = 0
    readonly: bool = False


def declaration_names(tokens, colon):
    """Return identifier indices immediately before a declaration's colon."""
    result = []
    i = colon-1
    while i >= 0 and tokens[i].kind == 'id':
        result.append(i)
        if i < 2 or tokens[i-1].text != ',': break
        i -= 2
    return list(reversed(result))


def alias_candidates(tokens):
    """Potential direct named types; retain invalid capacities as unknown types."""
    keys = [t.text.lower() for t in tokens]
    constants = CapacityConstants(tokens)
    result = []
    for i in range(2, len(tokens)-2):
        if keys[i] != '=' or tokens[i-1].kind != 'id' or keys[i-2] not in ('type', ';'):
            continue
        end = next((j for j in range(i+1, len(tokens)) if keys[j] == ';'), len(tokens))
        rhs = keys[i+1:end]
        if rhs and rhs[0] == 'string':
            try:
                capacity, close = constants.string_capacity(i+1)
                if close != end-1: capacity = None
            except ValueError: capacity = None
            result.append((i-1, i+1, end, capacity, None))
        elif len(rhs) == 1 and tokens[i+1].kind == 'id':
            result.append((i-1, i+1, end, None, rhs[0]))
    return result


def resolve_aliases(token_sets, initial=()):
    candidates = [(tokens[n].text.lower(), capacity, parent)
                  for tokens in token_sets for n, start, end, capacity, parent in alias_candidates(tokens)]
    candidates += [(name, capacity, None) for name, capacity in dict(initial).items()]
    # First discover every name reachable from a direct string type. Then
    # propagate sets of capacities; conflicting declarations never pick a winner
    # and forward references do not depend on the input module order.
    names = {name for name, capacity, parent in candidates if parent is None}
    while True:
        expanded = names | {name for name, capacity, parent in candidates if parent in names}
        if expanded == names: break
        names = expanded
    values = {name:set() for name in names}
    for name, capacity, parent in candidates:
        if name in names and parent is None: values[name].add(capacity)
        elif name in names and parent not in names: values[name].add(None)
    while True:
        changed = False
        for name, capacity, parent in candidates:
            if name not in names or parent not in names: continue
            merged = values[name] | values[parent]
            if merged != values[name]: values[name] = merged; changed = True
        if not changed: break
    return {name:next(iter(v)) if len(v) == 1 else None for name, v in values.items()}


def project_symbols(sources, paths=None, *, with_types=False, with_records=False, with_char_types=False):
    from .frontend import tokenize
    routines, strings = set(), set()
    token_sets = []
    for index, source in enumerate(sources):
        path = str(paths[index]) if paths is not None else '<source>'
        tokens = [t for t in tokenize(source, path) if t.kind not in ('space', 'comment')]
        token_sets.append(tokens)
    aliases = resolve_aliases(token_sets)
    from .chararrays import resolve_char_aliases
    char_aliases=resolve_char_aliases(token_sets)
    for tokens in token_sets:
        from .chararrays import char_arrays
        char_positions=char_arrays(tokens)
        for i, t in enumerate(tokens):
            if t.text.lower() in ('procedure', 'function') and i+1 < len(tokens):
                routines.add(tokens[i+1].text.lower())
            if (t.text.lower() == 'string' or t.text.lower() in aliases or t.text.lower() in char_aliases or i in char_positions) and i and tokens[i-1].text == ':':
                strings.update(tokens[n].text.lower() for n in declaration_names(tokens, i-1))
    if with_records or with_char_types:
        from .records import collect_records
        records=collect_records(token_sets,aliases,char_aliases=char_aliases)
        if with_char_types:return routines,strings,aliases,records,char_aliases
        return routines, strings, aliases, records
    return (routines, strings, aliases) if with_types else (routines, strings)


def lower_strings(tokens, path, routines=(), external_strings=(), external_types=(), external_records=(), external_char_types=(), project_storage=None, *, record_constants=(), checked_char_addresses=(), checked_string_pointer_types=(), approved_with=None, goz_window_strtofloat=False, string_arrays=None, decimal_append=None, fixed_record=None, checked_char_pointers=()):
    from .frontend import CompatibilityError
    from .records import prepare_records, parameter_regions
    imported_storage=project_storage.context(tokens,path,approved_with=approved_with) if project_storage is not None else {}
    aliases = resolve_aliases([tokens], external_types)
    from .chararrays import resolve_char_aliases,char_alias_candidates
    char_aliases=resolve_char_aliases([tokens],external_char_types)
    from .packed import guard_packed_arguments
    guard_packed_arguments(tokens,path,aliases,external_records,char_aliases)
    conflicts=aliases.keys()&char_aliases.keys()
    if conflicts:
        token=next((t for t in tokens if t.text.lower() in conflicts),tokens[0])
        raise CompatibilityError(path,token,'MP016','Named type is ambiguous between string and Char array')
    from .record_members import allowed_members,length_field_tokens
    length_members=length_field_tokens(tokens,path,project_storage)
    tokens, edits, record_members, field_accesses, field_names, record_crc_addresses, typed_nonstring_members = prepare_records(tokens,path,aliases,external_records,char_aliases,constant_names=record_constants,project=project_storage,approved_with=approved_with,string_arrays=string_arrays,fixed_record=fixed_record)
    raw_members=typed_nonstring_members | (allowed_members(tokens,path,project_storage,raw_byte_names=field_names) if field_names else set())
    external_strings = set(external_strings) | field_names
    from .fixed_string_arrays import prepare_fixed_string_arrays
    tokens, array_types, array_accesses = prepare_fixed_string_arrays(tokens,path,aliases,project_storage,approved_with)
    field_accesses.update(array_accesses)
    from .fixed_string_results import fixed_result_call, prepare_fixed_results
    tokens, result_aliases, result_calls, result_types, result_edits, result_renames = prepare_fixed_results(tokens,path,project_storage)
    edits.extend(result_edits)
    handled_literals, fixed_types = set(), set(result_aliases.values())
    def fail(i, message):
        raise CompatibilityError(path, tokens[i], 'MP016', message)
    keys = [t.text.lower() for t in tokens]
    from .callback_project import Module
    from .string_project import length_arguments,named_literals
    from .scoped_aliases import declared_names
    local_module = Module(tokens,path)
    literals = (project_storage.literals(local_module) if project_storage is not None
                else named_literals(local_module,length_arguments(local_module)))
    from .chararrays import char_arrays,validate_index
    char_positions={i:spec for i,spec in char_arrays(tokens).items()
                    if tokens[i].start not in checked_char_pointers}
    constants = CapacityConstants(tokens)
    from .string_literal_constants import concatenation_literal_definitions
    literal_declarations,folded_names=concatenation_literal_definitions(local_module,project_storage,constants)
    handled_literals.update(literal_declarations)

    def fixed_capacity(j):
        try: return constants.string_capacity(j)
        except ValueError as exc: fail(j, str(exc))
    all_string_positions = [i for i,key in enumerate(keys) if key=='string' and tokens[i].kind=='id'
                            and tokens[i].start not in checked_string_pointer_types and tokens[i].start not in result_types]
    string_positions = [i for i in all_string_positions if tokens[i].start not in record_members]
    length_positions = [i for i,t in enumerate(tokens) if t.kind=='id' and keys[i]=='length' and t.start not in record_members and t.start not in length_members]
    local_routines = {keys[i+1] for i, key in enumerate(keys[:-1]) if key in ('procedure', 'function')}
    declared_routines = set(routines) | local_routines
    owned_calls = {'rtrim': 'MikroRtrim', 'strtoword': 'MikroStrToWord',
                   'wordtostrwithzeros': 'MikroWordToStrWithZeros', 'hextobyte': 'MikroHexToByte',
                   'longwordtostr': 'MikroLongWordToStr', 'wordtohex': 'MikroWordToHex',
                   'strtoint': 'MikroStrToInt', 'hextolong': 'MikroHexToLong',
                   'strstr': 'MikroStrStr', 'strcmp': 'MikroStrCmp',
                   'strlen': 'MikroStringLength'}
    owned_calls = {name: 'MikroStrings.'+helper for name, helper in owned_calls.items() if name not in declared_routines}
    if 'strtofloat' not in declared_routines:
        if goz_window_strtofloat:
            from .goz_window_strtofloat import UNIT
            owned_calls['strtofloat'] = UNIT+'.ParseDecimal'
        else:
            owned_calls['strtofloat']='MikroStrings.MikroStrToFloat'
    if 'bytetostr' not in declared_routines:
        owned_calls['bytetostr']='MikroStrings.MikroByteToStr'
    if 'inttostr' not in declared_routines:
        owned_calls['inttostr']='MikroStrings.MikroIntToStr'
    if 'extendedtostr' not in declared_routines:
        owned_calls['extendedtostr']='MikroStrings.MikroExtendedToStr'
    conversions = {'bytetohex', 'wordtostr', 'ltrim', 'longinttohex', 'floattostr'}
    conversion_positions = [i for i,key in enumerate(keys) if key in conversions or
                            (key in owned_calls and i and keys[i-1] != '.'
                             and i+1 < len(keys) and keys[i+1] == '(')]
    scalar_char_positions=[i for i,k in enumerate(keys) if k=='char' and i and keys[i-1]==':']
    from .string_var_literals import lower_fixed_var_literal_calls, lower_var_string_literals
    if not string_positions and not char_positions and not scalar_char_positions and not external_strings and not length_positions and not conversion_positions and not aliases and not char_aliases and not field_accesses and not imported_storage and not literals and not folded_names:
        var_literal_edits,var_literals,_ = lower_var_string_literals(local_module,project_storage,{})
        return edits+var_literal_edits, var_literals | handled_literals, fixed_types
    active_strings = all_string_positions + list(char_positions) + [i for i,k in enumerate(keys) if k in aliases or k in char_aliases] + [i for i,_,_ in literals]
    if active_strings and any(k in ('object', 'class') for k in keys):
        fail(active_strings[0], 'Strings in modules containing objects/classes need a full scope/type checker')
    # Plain records do not change unrelated string storage. Identify their
    # complete bodies, including nested records, before considering variables.
    # Typed record accesses were resolved separately. Unresolved fields must not
    # inherit a preceding VAR section or enter the flat variable symbol table.
    record_stack = []
    for i, key in enumerate(keys):
        if tokens[i].kind != 'id': continue
        if key == 'record': record_stack.append(i)
        if record_stack:
            if i in char_positions and tokens[i].start not in record_members:
                fail(i,'Char array fields require a supported named record type')
            if (key == 'string' or key in aliases) and tokens[i].start not in record_members:
                fail(i, 'String record fields need typed field access and are not supported yet')
            if key in ('procedure', 'function', 'begin'):
                fail(i, 'Record methods are not supported with legacy strings')
            if key == 'end': record_stack.pop()
    if record_stack: fail(record_stack[-1], 'Unclosed record declaration')

    # Identify routine parameter groups independently of declarations and bodies.
    regions = parameter_regions(tokens)

    variables = {name:StringVariable(descriptor[1],False,descriptor[0]=='char_array',descriptor[2] if len(descriptor)>2 else 0) for name,descriptor in field_accesses.items()}
    variables.update((name,StringVariable(capacity,False)) for name,capacity in result_aliases.items())
    for name,descriptor in imported_storage.items():
        variables[name]=StringVariable(descriptor.capacity,False,descriptor.character_array,descriptor.lower_bound,descriptor.readonly)
    declarations = {i for i,t in enumerate(tokens) if t.start in record_members or t.start in array_types}
    if literals:
        from .const_pointers import enum_declarations
        names = declared_names(local_module) | enum_declarations(local_module)
        for i,stop,value in literals:
            name, capacity = keys[i], len(value)
            if name in variables or {j for j in names if keys[j]==name}!={i}:
                fail(i,'Named string literal is shadowed or duplicated')
            variables[name] = StringVariable(capacity,False,readonly=True)
            edits.append((tokens[i+1].start,tokens[i+1].end,f': array[0..{capacity}] of System.Byte ='))
            expression = tokens[i+2:stop]
            encoded = '('+','.join(map(str,[ord(c) for c in value]+[0]))+')'
            edits.append((expression[0].start,expression[0].end,encoded))
            edits.extend((t.start,t.end,'') for t in expression[1:])
            handled_literals.update(t.start for t in expression if t.kind=='literal' or t.text=='#')
            declarations.update(range(i,stop))
    declared_other = set()
    for n,start,end,descriptor,parent in char_alias_candidates(tokens):
        name=keys[n]
        if name not in char_aliases:continue
        spec=char_aliases[name]
        if spec is None:fail(n,'Named Char array has ambiguous or unsupported bounds')
        declarations.update(range(n,end))
        if parent is None:
            capacity,lower=spec
            edits.append((tokens[start].start,tokens[end-1].end,f'array[{lower}..{lower+capacity}] of System.Byte'))
    local_string_aliases = {}
    for n, start, end, capacity, parent in alias_candidates(tokens):
        if keys[n] not in aliases: continue
        local_string_aliases.setdefault(keys[n],[]).append((n,end,parent))
        capacity = aliases[keys[n]]
        if capacity is None or not 1 <= capacity <= 65534:
            fail(n, 'Named string type has an ambiguous or unsupported capacity')
        declarations.update(range(n, end))
        if parent is None:
            edits.append((tokens[start].start, tokens[end-1].end,
                          f'array[0..{capacity}] of System.Byte'))
    for i, key in enumerate(keys):
        if key != ':' or i in declarations: continue
        names = declaration_names(tokens, i)
        if not names or i+1 >= len(tokens): continue
        is_alias = keys[i+1] in aliases
        is_char_alias = keys[i+1] in char_aliases
        is_char_array = i+1 in char_positions
        if keys[i+1] != 'string' and not is_alias and not is_char_array and not is_char_alias:
            declared_other.update(keys[n] for n in names)
            continue
        j = i+1
        lower=0
        readonly=False
        if is_alias and (aliases[keys[j]] is None or not 1 <= aliases[keys[j]] <= 65534):
            fail(j, 'Named string type has an ambiguous or unsupported capacity')
        region = next((r for r in regions if r[0] <= i < r[1]), None)
        if is_char_alias:
            spec=char_aliases[keys[j]]
            if spec is None:fail(j,'Named Char array has ambiguous or unsupported bounds')
            if region and not region[2]:fail(j,'Named Char array parameters require var')
            if not region:
                section=next((keys[k] for k in range(names[0]-1,-1,-1) if keys[k] in ('var','const','type','begin','implementation','end')),None)
                if section!='var':fail(j,'Named Char arrays require direct variable declarations')
            capacity,lower=spec;end=j;replacement=None
        elif is_char_array:
            if region:fail(j,'Direct Char array parameters are not supported; use a fixed string parameter')
            previous_section=next((keys[k] for k in range(names[0]-1,-1,-1)
                                   if keys[k] in ('var','const','type','begin','implementation','end')),None)
            if previous_section!='var':fail(j,'Only directly declared Char buffer variables are supported')
            capacity,end,lower=char_positions[j]
            if capacity is None:fail(j,'Char buffers require supported nonnegative bounds and capacity 1..65534')
            replacement=f'array[{lower}..{lower+capacity}] of System.Byte'
        elif region and is_alias:
            if not region[2]: fail(j, 'Named string parameters require var; value and const forms are unverified')
            capacity, end, replacement = aliases[keys[j]], j, None
        elif region:
            if not region[2]: fail(j, 'String parameters require var; value and const forms are unverified')
            if keys[j+1] == '[':
                capacity, end = fixed_capacity(j)
                replacement = f'__APCString{capacity}'
                fixed_types.add(capacity)
            else:
                capacity, end = None, j
                replacement = 'array of System.Byte'
        else:
            previous_section = next((keys[k] for k in range(names[0]-1, -1, -1)
                                     if keys[k] in ('var', 'const', 'type', 'begin', 'implementation', 'end')), None)
            if previous_section == 'const':
                boundary=max((k for k in range(names[0]) if keys[k] in ('program','unit','implementation')),default=0)
                if len(names)!=1 or any(k in ('procedure','function','begin') for k in keys[boundary:names[0]]):
                    fail(j,'String constants require a unique module-level declaration')
                readonly=True
            elif previous_section != 'var': fail(j, 'Only direct string variable declarations are supported')
            if is_alias:
                capacity, end, replacement = aliases[keys[j]], j, None
            else:
                capacity, end = fixed_capacity(j)
                replacement = f'array[0..{capacity}] of System.Byte'
        if readonly:
            if end+1>=len(tokens) or keys[end+1]!='=':fail(j,'String constant requires a constant ASCII initializer')
            stop=next((k for k in range(end+2,len(tokens)) if keys[k]==';'),len(tokens))
            if stop==len(tokens):fail(j,'Unterminated string constant')
            from .literals import constant_string,constant_string_aggregate
            expression=tokens[end+2:stop]
            aggregate=bool(expression and expression[0].text=='(')
            if is_alias:
                from .const_pointers import enum_declarations
                candidates=local_string_aliases.get(keys[j],())
                alias_index, alias_end, parent = candidates[0] if len(candidates)==1 else (0,len(tokens),None)
                alias_boundary=max((k for k in range(alias_index) if keys[k] in ('program','unit','implementation')),default=0)
                visible=declared_names(local_module)|enum_declarations(local_module)
                if (not aggregate or parent is not None or alias_end>=j
                        or any(k in ('procedure','function','begin') for k in keys[alias_boundary:alias_index])
                        or {n for n in visible if keys[n]==keys[j]}!={alias_index}):
                    fail(j,'Aliased string aggregates require one preceding direct local string[N] type')
            try:
                if aggregate:
                    raw=constant_string_aggregate(expression,capacity)
                else:
                    value=constant_string(expression,allow_single_code=True,allow_hex_codes=True)
                    if len(value)>capacity:raise ValueError('String constant exceeds declared capacity')
                    raw=[ord(c) for c in value]+[0]*(capacity+1-len(value))
            except ValueError as exc:fail(j,str(exc))
            encoded='('+','.join(map(str,raw))+')'
            edits.append((expression[0].start,expression[0].end,encoded))
            edits.extend((t.start,t.end,'') for t in expression[1:])
            handled_literals.update(t.start for t in expression if t.kind=='literal' or t.text=='#')
            declarations.update(range(end+1,stop))
        elif end+1 >= len(tokens) or keys[end+1] not in (';', ')'):
            fail(j, 'String initializers and compound type declarations are not supported')
        for n in names:
            var = StringVariable(capacity, region is not None and capacity is None,is_char_array or is_char_alias,lower,readonly)
            if readonly and keys[n] in variables:fail(n,'String constant name is shadowed or duplicated')
            if keys[n] in variables and variables[keys[n]] != var:
                fail(n, 'Shadowed string names with different types are not supported')
            variables[keys[n]] = var
            declarations.add(n)
        declarations.update(range(j, end+1))
        if replacement is not None: edits.append((tokens[j].start, tokens[end].end, replacement))
    for i in string_positions:
        if i not in declarations: fail(i, 'String return types and compound storage declarations are not supported')
    for i in char_positions:
        if i not in declarations:fail(i,'Char buffer aliases and unsupported compound declarations require typed handling')
    for i,key in enumerate(keys):
        if key not in char_aliases or i in declarations:continue
        if char_aliases[key] is None:fail(i,'Named Char array has ambiguous or unsupported bounds')
        if i>=2 and keys[i-2:i]==['sizeof','('] and i+1<len(keys) and keys[i+1]==')':continue
        fail(i,'Named Char array type requires a direct declaration, var parameter or SizeOf')
    from .fixed_string_pointers import fixed_string_pointer_types
    declarations.update(fixed_string_pointer_types(local_module,aliases,local_string_aliases,variables,project_storage))
    for i, key in enumerate(keys):
        if key not in aliases or i in declarations: continue
        if aliases[key] is None or not 1 <= aliases[key] <= 65534:
            fail(i, 'Named string type has an ambiguous or unsupported capacity')
        if i >= 2 and keys[i-2:i] == ['sizeof', '('] and i+1 < len(keys) and keys[i+1] == ')':
            continue
        fail(i, 'Named string type is only supported in direct declarations, var parameters and SizeOf')
    for name in variables.keys() & declared_other:
        fail(next(i for i, k in enumerate(keys) if k == name), 'A string name also declares a non-string value in this module')

    from .ascii import string_index_literals
    ascii_edits, ascii_literals, ascii_elements = string_index_literals(tokens,variables,local_module,project_storage)
    edits.extend(ascii_edits)
    handled_literals.update(ascii_literals)

    from .string_byte_append import lower_byte_appends
    append_edits, append_positions, append_char_reads = lower_byte_appends(local_module,variables,approved_with)
    edits.extend(append_edits)
    from .characters import lower_characters
    char_edits, char_literals, char_elements = lower_characters(
        tokens,variables,path,local_module,project_storage,append_char_reads)
    edits.extend(char_edits)
    handled_literals.update(char_literals)
    char_elements.update(ascii_elements)
    from .chararrays import casted_element_stores,direct_char_buffer_stores,direct_char_buffer_pointer_stores
    cast_edits,cast_elements=casted_element_stores(tokens,variables)
    edits.extend(cast_edits);char_elements.update(cast_elements)
    store_edits,store_literals,store_elements=direct_char_buffer_stores(tokens,variables,local_module,project_storage)
    edits.extend(store_edits);handled_literals.update(store_literals);char_elements.update(store_elements)
    load_edits,load_literals,load_elements=direct_char_buffer_pointer_stores(tokens,variables,local_module,project_storage)
    edits.extend(load_edits);handled_literals.update(load_literals);char_elements.update(load_elements)
    from .char_digit_pairs import lower_char_digit_pairs
    digit_edits,digit_literals,digit_elements = lower_char_digit_pairs(
        local_module,variables,constants,project_storage,fail)
    edits.extend(digit_edits)
    handled_literals.update(digit_literals)
    char_elements.update(digit_elements)
    from .chararrays import checked_memcpy_char_sources
    checked_char_addresses = set(checked_char_addresses) | record_crc_addresses | checked_memcpy_char_sources(
        local_module, variables, project_storage
    )
    from .char_calls import byte_call_elements
    char_elements.update(byte_call_elements(tokens,variables,path,project_storage))
    var_literal_edits,var_literals,var_string_expressions = lower_var_string_literals(local_module,project_storage,variables)
    edits.extend(var_literal_edits)
    handled_literals.update(var_literals)
    fixed_literal_edits, fixed_literals = lower_fixed_var_literal_calls(local_module,project_storage,aliases)
    edits.extend(fixed_literal_edits)
    handled_literals.update(fixed_literals)
    from .imported_fixed_literals import imported_fixed_calls
    imported_edits, imported_literals = imported_fixed_calls(local_module,project_storage,aliases)
    edits.extend(imported_edits)
    handled_literals.update(imported_literals)
    from .named_string_reference import constant_edits
    edits.extend(constant_edits(local_module,project_storage,constants,variables))

    owned_openings = set()
    for i in conversion_positions:
        if i+1>=len(tokens) or keys[i+1]!='(':
            fail(i,'String conversion requires a direct call')
        depth,commas,closing=1,[],None
        for j in range(i+2,len(tokens)):
            if keys[j]=='(':depth+=1
            elif keys[j]==')':
                depth-=1
                if depth==0:closing=j;break
            elif keys[j]==',' and depth==1:commas.append(j)
        if keys[i] == 'strcmp':
            if closing != i+5 or commas != [i+3]:
                fail(i, 'StrCmp requires direct string buffers or one ASCII literal')
            left, right = i+2, i+4
            if keys[left] not in variables and keys[right] not in variables:
                fail(i, 'StrCmp requires at least one directly declared string buffer')
            for position in (left, right):
                if keys[position] in variables:
                    continue
                literal = tokens[position]
                if literal.kind != 'literal':
                    fail(position, 'StrCmp requires a directly declared string buffer or one ASCII literal')
                from .literals import constant_string
                try:
                    constant_string([literal])
                except ValueError as exc:
                    fail(position, str(exc))
                handled_literals.add(literal.start)
            valid = True
        elif keys[i] == 'strstr':
            if closing != i+5 or commas != [i+3] or keys[i+2] not in variables:
                fail(i, 'Strstr requires a directly declared string and one string or ASCII literal pattern')
            pattern = tokens[i+4]
            if pattern.kind == 'literal':
                from .literals import constant_string
                try:constant_string([pattern])
                except ValueError as exc:fail(i+4,str(exc))
                handled_literals.add(pattern.start)
            elif keys[i+4] not in variables:
                fail(i+4, 'Strstr pattern requires a directly declared string or one ASCII literal')
            valid = True
        elif keys[i] in ('bytetostr','inttostr','wordtostrwithzeros', 'longwordtostr', 'wordtohex'):
            valid=(closing is not None and len(commas)==1 and commas[0]>i+2 and
                   closing==commas[0]+2 and keys[closing-1] in variables)
            if valid:
                dest=variables[keys[closing-1]]
                width={'bytetostr':3,'inttostr':6, 'wordtostrwithzeros':5, 'longwordtostr':10, 'wordtohex':4}[keys[i]]
                if dest.capacity is not None and dest.capacity<width:
                    unit='characters' if keys[i] in ('bytetostr','inttostr','longwordtostr') else 'digits'
                    fail(i,f'{tokens[i].text} requires room for {width} {unit} and a zero terminator')
        elif keys[i] == 'hextobyte':
            valid=closing==i+3 and not commas and keys[i+2] in variables
            if valid:
                source=variables[keys[i+2]]
                if source.capacity is not None and source.capacity<1:
                    fail(i,'HexToByte requires a buffer with at least two bytes')
        elif keys[i]=='extendedtostr':
            valid=(closing is not None and len(commas)==1 and commas[0]>i+2
                   and closing==commas[0]+2 and keys[closing-1] in variables)
        elif keys[i] == 'ltrim' or keys[i] in owned_calls:
            valid=closing==i+3 and not commas and keys[i+2] in variables
        else:
            valid=(closing is not None and len(commas)==1 and commas[0]>i+2 and
                   closing==commas[0]+2 and keys[closing-1] in variables)
        if not valid:fail(i,'String conversion requires a directly declared string or supported field/buffer destination')

        if keys[i] in owned_calls:
            edits.append((tokens[i].start, tokens[i].end, owned_calls[keys[i]]))
            owned_openings.add(i+1)

    callable_names = declared_routines | conversions | {'longwordtohex', 'sizeof', 'length'}
    last_index = {i for i in length_positions if i+5 < len(keys) and
                  keys[i+4] == '-' and tokens[i+5].kind == 'number' and keys[i+5] == '1'}
    covered_operators = {i+4 for i in last_index}
    if last_index and 'mikrostringlastindex' in set(routines) | local_routines:
        fail(min(last_index), 'MikroStringLastIndex is reserved for generated unsigned arithmetic')
    for i, key in enumerate(keys):
        if key == 'mikrostringlastindex': fail(i, 'MikroStringLastIndex is reserved for generated unsigned arithmetic')

    def copy_loop_bound(i, statement_end):
        if (i<5 or i not in last_index or keys[i-5]!='for' or keys[i-3:i]!=[':=','0','to']
                or keys[i+6:i+7]!=['do'] or '^.' not in keys[i+2]):
            return None
        counter, source = keys[i-4], keys[i+2]
        body = keys[i+7:statement_end]
        if len(body)<9 or body[-5:]!=[':=',source,'[',counter,']']:
            return None
        dest = body[:-5]
        opening = next((j for j,k in enumerate(dest) if k=='['),len(dest))
        if (opening==len(dest) or not opening or opening%2!=1 or dest[-1]!=']'
                or any(k!='.' for k in dest[1:opening:2])
                or any(tokens[i+7+j].kind!='id' or not dest[j].isidentifier() for j in range(0,opening,2))
                or dest[0]==source.split('^.',1)[0]):
            return None
        indices = dest[opening+1:-1]
        if (not indices or len(indices)%2!=1 or indices[-1]!=counter
                or any(k!='+' for k in indices[1::2])
                or any(tokens[i+8+opening+j].kind not in ('id','number','hex')
                       or (tokens[i+8+opening+j].kind=='id' and not indices[j].isidentifier())
                       for j in range(0,len(indices),2))):
            return None

        from .ram_scopes import ScalarScopes

        def unsupported(_index,_reason):
            raise ValueError

        try:
            scope=ScalarScopes(local_module,{'integer':'integer'},unsupported)
            binding=scope.resolve(i-4)
        except ValueError:
            return None
        if binding.storage!='local' or binding.kind!='integer' or 'integer' in scope.names:
            return None
        return i-5,i+6

    def length_threshold(i):
        # A nonnegative constant breaks neither the unsigned comparison nor the source evaluation order.
        if (i+8 >= len(keys) or keys[i+4] not in ('=','<>','<','>','<=','>=')
                or keys[i+6] != '+' or keys[i+8] not in (')','and','or','then','do',';','end','else')):
            return None
        try:
            return constants.expression(i+5,i+8)
        except ValueError:
            return None

    from .string_byte_pair import length_capacity_guard
    capacity_guards = {}
    for i in length_positions:
        guard = length_capacity_guard(local_module,i,variables,constants,project_storage)
        if guard is not None:
            lengths,operators,statement,guard_edits = guard
            edits.extend(guard_edits)
            capacity_guards.update((length,statement) for length in lengths)
            covered_operators.update(operators)

    for i in length_positions:
        if ('length' in set(routines) | local_routines or i == 0 or
                keys[i-1] in ('.', '@') or i+3 >= len(keys) or
                keys[i+1] != '(' or keys[i+3] != ')' or
                keys[i+2] not in variables):
            fail(i, 'Length requires one directly declared string variable; overrides and qualified calls are unsupported')
        # Only the exact Length(s)-1 form has an explicit unsigned lowering.
        # Other arithmetic remains blocked, including outside parentheses, so
        # surrounding operations cannot silently acquire FPC's signed promotion.
        start = next((j+1 for j in range(i-1, -1, -1) if keys[j] == ';'), 0)
        end = next((j for j in range(i+4, len(keys)) if keys[j] == ';'), len(keys))
        # A checked byte-copy FOR has a separate bound and assignment.
        # The destination offset belongs to the assignment after DO.
        start,end = copy_loop_bound(i,end) or (start,end)
        comparisons=('=','<>','<','>','<=','>=')
        scalar_tokens=('id','number','hex')
        condition_end = {'if':'then', 'while':'do'}
        if (i>=3 and keys[i-3] in condition_end and tokens[i-2].kind in scalar_tokens
                and keys[i-1] in comparisons and keys[i+4:i+5]==[condition_end[keys[i-3]]]):
            start,end=i-3,i+4
        elif (i and keys[i-1] in condition_end and i+6<len(keys) and keys[i+4] in comparisons
                and tokens[i+5].kind in scalar_tokens and keys[i+6]==condition_end[keys[i-1]]):
            start,end=i-1,i+6
        from .string_byte_pair import byte_length_threshold, byte_pair_guard
        first = byte_pair_guard(local_module,i,variables)
        if first is not None:
            # The legacy Byte temporary wraps at 255 before Length is called.
            # Widen the index in this bounds guard so both subsequent reads are valid.
            edits.append((tokens[first].start,tokens[first].end,f'System.LongWord({tokens[first].text})'))
            covered_operators.add(first+1)
        else:
            guard = byte_length_threshold(local_module,i,project_storage)
            if guard is not None:
                start,end,addition,index = guard
                index_token = tokens[index]
                edits.append((index_token.start,index_token.end,f'System.LongWord({index_token.text})'))
                covered_operators.add(addition)
        if (i > 0 and keys[i-1]=='(' and keys[i+4:i+5]==['-']
                and i+9<len(keys) and tokens[i+5].kind in ('id','number','hex')
                and keys[i+6:i+10]==[')','and','1',')']):
            # The low bit of a difference is the XOR of the input low bits.
            edits.append((tokens[i+4].start,tokens[i+4].end,'xor'))
            covered_operators.add(i+4)
            if (i>=3 and keys[i-3:i]==['if','(','(']
                    and keys[i+10:i+13] in (['<>','0','then'],['=','0','then'])):
                start,end = i-3,i+12
        threshold = length_threshold(i)
        if threshold is not None:
            edits.append((tokens[i+5].start,tokens[i+7].end,str(threshold)))
            covered_operators.add(i+6)
            preceding = i-1
            while preceding >= start and keys[preceding]=='(':
                preceding -= 1
            if preceding >= start and keys[preceding] in ('if','while'):
                control_end = next((j for j in range(i+8,end) if keys[j] in ('then','do')),None)
                if control_end is not None:
                    start,end = preceding,control_end
        start,end = capacity_guards.get(i,(start,end))
        if any(j not in covered_operators and tokens[j].kind != 'literal' and keys[j] in
               ('+', '-', '*', '/', 'div', 'mod', 'shl', 'shr') for j in range(start, end)):
            fail(i, 'Length arithmetic needs legacy integer-promotion rules; arithmetic in this statement is not supported yet')
        helper = 'MikroStringLastIndex' if i in last_index else 'MikroStringLength'
        edits.append((tokens[i].start, tokens[i].end, helper))
        if i in last_index:
            # Keep comments and coordinates surrounding the removed operator.
            edits.append((tokens[i+4].start, tokens[i+4].end, ''))
            edits.append((tokens[i+5].start, tokens[i+5].end, ''))
    # These have FPC array meanings or unimplemented legacy library semantics.
    forbidden_calls = {'high', 'low', 'setlength', 'concat', 'copy', 'delete',
                       'insert', 'pos', 'str', 'write', 'writeln', 'read', 'readln', 'pchar'}
    from .string_copy import visible_copy_calls
    copy_calls = visible_copy_calls(local_module,project_storage,variables)
    imported_names = set(external_strings)-variables.keys()-declared_other
    from .string_literal_constants import LiteralStringConstants
    literal_constants=None
    tail_char=None
    concat_snapshots=None

    def result_snapshots():
        nonlocal concat_snapshots
        if concat_snapshots is None:
            from .fixed_string_results import ResultSnapshots
            concat_snapshots=ResultSnapshots(local_module,approved_with)
        return concat_snapshots

    def named_literal(token):
        nonlocal literal_constants
        if literal_constants is None:
            literal_constants=LiteralStringConstants(local_module,project_storage,constants)
        try:
            return literal_constants.literal(token)
        except ValueError as exc:
            raise ValueError('Only literal and decimal ASCII code concatenation is supported; named constants require one visible ASCII string declaration') from exc

    used = set(var_string_expressions) | append_positions
    for i, key in enumerate(keys):
        if i in declarations or tokens[i].kind != 'id': continue
        if key in field_names and i and keys[i-1]=='.' and tokens[i].start not in raw_members:
            fail(i, 'String field access requires a directly declared record variable or var parameter')
        # Flat project names include unrelated routine parameters. Qualified
        # imports are checked by StringProject, and string fields above.
        qualified = i and keys[i-1] == '.' and project_storage is not None
        if key in imported_names and not qualified:
            fail(i, 'Imported string variables must be accessed through a supported var string routine')
        before = keys[i-1] if i else ''
        after = keys[i+1] if i+1 < len(keys) else ''
        if key not in variables and key in folded_names and (before=='@' or after=='['):
            try:
                named_literal(tokens[i])
            except ValueError:
                pass
            else:
                fail(i,'Untyped string constant has no verified byte address or zero-based indexing')
        if key not in variables or i in used: continue
        if before == '.': fail(i, 'Qualified string access is not supported')
        if after == '[':
            if variables[key].readonly:
                depth=1;end=i+2
                while end<len(tokens) and depth:
                    if keys[end]=='[':depth+=1
                    elif keys[end]==']':depth-=1
                    end+=1
                if end<len(tokens) and keys[end]==':=':
                    fail(i,'String constant is read-only')
                if i>=2 and keys[i-1]=='(' and keys[i-2] in ('inc','dec'):
                    fail(i,'String constant is read-only')
            if variables[key].character_array and i not in char_elements and tokens[i].start not in checked_char_addresses:
                try:validate_index(tokens,i)
                except ValueError as exc:fail(i,str(exc))
            if (not variables[key].character_array and keys[i+3:i+5]==[']',':=']
                    and keys[i+6:i+7]==['('] and tokens[i+5].kind=='id'):
                if tail_char is None:
                    from .string_tail_char import StringTailChar
                    tail_char=StringTailChar(local_module,project_storage,approved_with)
                edits.extend(tail_char.element_store(i,variables[key]))
            continue  # Other legacy string indexing already has the required zero origin.
        if before == '@':
            if variables[key].parameter: fail(i, 'Address of an open string parameter is not supported')
            continue
        if after == ':=':
            if variables[key].readonly:fail(i,'String constant is read-only')
            stop=next((j for j in range(i+2,len(tokens)) if keys[j] in (';','end','else')),len(tokens))
            if stop==len(tokens):fail(i,'Unterminated string assignment')
            rhs = tokens[i+2]
            rhs_end=tokens[stop-1].end
            expression=tokens[i+2:stop]
            if tokens[i].start==decimal_append:
                from .goz_window_strtofloat import G2T_SUFFIX_CODE
                edits.append((tokens[i].start,rhs_end,G2T_SUFFIX_CODE))
                handled_literals.add(tokens[stop-1].start)
                used.add(i+2)
                continue
            from .sbit_calls import argument_spans
            if (key in result_aliases and keys[i+2:i+6]==[key,'+','char','(']
                    and argument_spans(keys,i+5)==[(i+6,stop-1)] and keys[stop-1]==')'):
                edits.extend(((tokens[i].start,tokens[i].start,'MikroStrings.MikroStringAppendChar('),
                              (tokens[i+1].start,tokens[i+3].end,','),
                              (tokens[i+4].start,tokens[i+4].start,'System.Byte('),
                              (rhs_end,rhs_end,'))')))
                used.add(i+2)
                continue
            result_header = fixed_result_call(keys,i+2,stop,result_calls)
            if result_header is not None:
                destination = variables[key]
                if (destination.character_array or destination.capacity is None
                        or result_header.capacity > destination.capacity):
                    fail(i+2,'Fixed string result requires a compatible destination capacity')
                edits.extend(((tokens[i].start,tokens[i].start,'MikroStringCopy('),
                              (tokens[i+1].start,tokens[i+1].end,','),
                              (rhs_end,rhs_end,')')))
                continue
            if result_calls and '(' in keys[i+2:stop] and '+' in keys[i+2:stop]:
                from .fixed_string_results import concat_fixed_result
                try:
                    fixed_concat=concat_fixed_result(
                        tokens,keys,variables[key].capacity,i+2,stop,result_calls,named_literal,result_snapshots)
                except ValueError as exc:
                    fail(i+2,str(exc))
                if fixed_concat is not None:
                    result_edits,allowed=fixed_concat
                    edits.extend(result_edits)
                    handled_literals.update(allowed)
                    if keys[i+2]==key:
                        used.add(i+2)
                    continue
            if (len(expression)>=5 and any(token.text=='+' for token in expression)
                    and any(token.text=='(' for token in expression)):
                if tail_char is None:
                    from .string_tail_char import StringTailChar
                    tail_char=StringTailChar(local_module,project_storage,approved_with)
                try:
                    final_char=tail_char.edits(i+2,stop,i,variables[key],named_literal,
                                               result_snapshots if key in result_aliases or not variables[key].character_array else None)
                except ValueError as exc:
                    fail(i+2,str(exc))
                if final_char is not None:
                    char_edits,allowed=final_char
                    edits.extend(char_edits)
                    handled_literals.update(allowed)
                    if keys[i+2]==key:
                        used.add(i+2)
                    continue
            if any(t.text=='+' for t in expression) and any(t.kind=='id' and t.text.lower() in variables for t in expression):
                from .concat import concat_parts
                try:concat_edits,allowed,consumed=concat_parts(expression,variables,tokens[i],tokens[i+1],named_literal)
                except ValueError as exc:fail(i+2,str(exc))
                edits.extend(concat_edits)
                handled_literals.update(allowed)
                used.update(j for j in range(i+2,stop) if tokens[j].start in consumed)
                continue
            if rhs.kind == 'literal' or rhs.text=='#':
                if variables[key].parameter:
                    fail(i+2, 'Literal assignment to an unsized string parameter is not supported by the reference compiler')
                from .literals import constant_string
                expression=tokens[i+2:stop]
                try:value=constant_string(expression,resolve_name=named_literal)
                except ValueError as exc:fail(i+2,str(exc))
                if variables[key].capacity is not None and len(value) > variables[key].capacity:
                    fail(i+2, 'String literal exceeds destination capacity')
                helper = 'MikroStringAssignLiteral'
                handled_literals.update(t.start for t in expression if t.kind=='literal' or t.text=='#')
                if len(expression)>1:
                    # Keep comments/newlines between tokens and their source coordinates.
                    encoded=''.join('#'+str(ord(c)) for c in value) or "''"
                    edits.append((rhs.start,rhs.end,encoded))
                    edits.extend((t.start,t.end,'') for t in expression[1:])
            elif stop==i+3 and rhs.kind == 'id' and keys[i+2] in variables:
                dest, source = variables[key], variables[keys[i+2]]
                if dest.capacity is not None and source.capacity is not None and source.capacity > dest.capacity:
                    fail(i+2, 'Source string capacity exceeds destination capacity')
                helper = 'MikroStringCopy'
                used.add(i+2)
            else: fail(i+2, 'String assignment requires a declared string variable or ASCII literal')
            edits.extend([(tokens[i].start, tokens[i].start, helper+'('),
                          (tokens[i+1].start, tokens[i+1].end, ','),
                          (rhs_end, rhs_end, ')')])
            continue
        # A whole string may be passed only as a direct, simple routine argument.
        if before not in ('(', ',') or after not in (',', ')'):
            fail(i, 'Unsupported whole-string operation')
        depth, opening = 0, None
        for j in range(i-1, -1, -1):
            if keys[j] == ')': depth += 1
            elif keys[j] == '(':
                if depth == 0:
                    opening = j
                    break
                depth -= 1
        callee = keys[opening-1] if opening and tokens[opening-1].kind == 'id' else ''
        if (opening not in copy_calls and opening not in owned_openings
                and (callee not in callable_names or callee in forbidden_calls)):
            fail(i, 'String argument requires a declared routine or a supported compatibility function')
        readonly_call = callee in ('strstr','strcmp','strlen','strtofloat') and opening in owned_openings
        if variables[key].readonly and callee not in ('sizeof','length') and not readonly_call:
            fail(i,'String constant cannot be passed as a mutable or unverified whole-string argument')
        if callee == 'sizeof' and variables[key].parameter:
            fail(i, 'SizeOf an unsized string parameter has not been validated')
        if callee == 'bytetohex' and variables[key].capacity is not None and variables[key].capacity < 2:
            fail(i, 'ByteToHex requires room for 2 digits and a zero terminator')
        if callee in ('longwordtohex','longinttohex') and variables[key].capacity is not None and variables[key].capacity < 8:
            fail(i, 'LongWordToHex/LongIntToHex require room for 8 digits and a zero terminator')
        if callee == 'floattostr' and variables[key].capacity is not None and variables[key].capacity < 7:
            fail(i, 'FloatToStr requires at least 7 characters and a zero terminator; larger results are checked at runtime')
        if callee == 'wordtostr' and variables[key].capacity is not None and variables[key].capacity < 5:
            fail(i, 'WordToStr requires room for 5 characters and a zero terminator')
    edits.extend(rename for rename in result_renames
                 if not any(start <= rename[0] < end for start,end,_ in edits))
    return edits, handled_literals, fixed_types
