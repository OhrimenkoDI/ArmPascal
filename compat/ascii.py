"""Literal byte values in explicit casts and proven string-element contexts.

Use explicit byte arithmetic only in checked stores. Keep each removed token's
source span separate to preserve comments.
"""


def ordinal(tokens, start):
    t=tokens[start]
    if t.kind=='literal' and len(t.text)==3 and 1<=ord(t.text[1])<=127:
        return ord(t.text[1]),start+1
    if t.text=='#' and start+1<len(tokens):
        n=tokens[start+1]
        if (n.kind=='number' and n.text.isascii() and len(n.text)<=3 and n.text==str(int(n.text)) and
                t.end==n.start and 0<=int(n.text)<=255):
            return int(n.text),start+2
    return None


def replacement(tokens,start,value,end):
    return ([(tokens[start].start,tokens[start].end,f'System.Byte({value})')]+
            [(t.start,t.end,'') for t in tokens[start+1:end]])


BYTE_STORE_START = {'begin',';',':','then','else','do','repeat'}
BYTE_STORE_END = {';','end','else','until'}


def byte_store_value(keys, end):
    """Recognize the end of a literal store or a literal plus Byte cast."""
    if keys[end:end+1] == ['+'] and keys[end+1:end+3] == ['byte','(']:
        from .sbit_calls import argument_spans

        args = argument_spans(keys,end+2)
        if len(args)!=1:
            return False
        end = args[0][1]+1
    return end<len(keys) and keys[end] in BYTE_STORE_END


def byte_cast_literals(tokens):
    edits,handled=[],set()
    keys=[t.text.lower() for t in tokens]
    for i,t in enumerate(tokens):
        if i<2 or keys[i-2:i]!=['byte','('] or (i>=3 and keys[i-3]=='.'):continue
        parsed=ordinal(tokens,i)
        if parsed is None:continue
        value,end=parsed
        if end<len(tokens) and keys[end]==')':
            edits.extend(replacement(tokens,i,value,end));handled.add(t.start)
    return edits,handled


def index_operand_types(module):
    from .scoped_aliases import declared_names
    keys, tokens = module.keys, module.tokens
    types = {}
    for i in declared_names(module):
        end = i+1
        while end+1 < len(keys) and keys[end] == ',' and tokens[end+1].kind == 'id':
            end += 2
        kind = None
        if (end+2 < len(keys) and keys[end] == ':' and keys[end+2] in (';',')')
                and keys[i-1] not in ('function','procedure','operator')):
            kind = keys[end+1]
        types.setdefault(keys[i],set()).add(kind)
    return types


def copy_terminator_types(module, destination):
    from .ram_scopes import ScalarScopes

    def unresolved(_index, reason):
        raise ValueError(reason)

    try:
        scopes = ScalarScopes(module, {'string': 'string', 'integer': 'integer', 'word': 'word'}, unresolved)
        receiver = scopes.resolve(destination)
        counter = scopes.resolve(destination+2)
        start = scopes.resolve(destination+4)
    except ValueError:
        return False

    return (receiver.kind == 'string' and receiver.storage == 'var-parameter'
            and counter.kind == 'integer' and start.kind == 'word'
            and not scopes.names.keys() & {'integer', 'word', 'string'})


def builtin_byte(module, project, additional_names=()):
    from .const_pointers import enum_declarations
    from .scoped_aliases import declared_names
    from .sbit_bindings import public_names

    protected = {'byte','system',*additional_names}
    declared = {module.keys[i] for i in declared_names(module) | enum_declarations(module)}
    if module.name in protected or declared & protected:
        return False
    for dependency,_ in module.imports:
        owners = [owner for owner in getattr(project,'modules',())
                  if owner.is_unit and owner.name==dependency]
        if len(owners)!=1 or protected & public_names(owners[0]):
            return False
    return True


def byte_sum_scope(module, project):
    from .ram_scopes import ScalarScopes
    from .sbit_bindings import named_with_scopes

    if not builtin_byte(module,project):
        return None

    def unsupported(*_):
        raise ValueError

    ranges = named_with_scopes(module)
    if ranges is None:
        return None
    try:
        return ScalarScopes(module,{'byte':'byte'},unsupported),ranges
    except ValueError:
        return None


def string_index_literals(tokens,variables,module,project=None):
    from .chararrays import index_in_bounds

    edits,handled,buffer_elements=[],set(),set()
    keys=[t.text.lower() for t in tokens]
    relations={'=','<>','<','>','<=','>='}
    starts={'(',':=','if','while','until','and','or'}
    ends={')','then','do','and','or',';','end','else'}
    constants=None
    checked_byte_scope = False
    byte_scope = None
    char_cast_ranges = None

    def checked_byte(index):
        nonlocal checked_byte_scope, byte_scope
        if not checked_byte_scope:
            byte_scope = byte_sum_scope(module,project)
            checked_byte_scope = True
        if byte_scope is None:
            return False
        scopes,ranges = byte_scope
        if any(start<=index<=stop for start,stop in ranges):
            return False
        try:
            return scopes.resolve(index).kind=='byte'
        except ValueError:
            return False

    for i,key in enumerate(keys):
        storage = variables.get(key)
        if storage is None or i+4>=len(tokens) or keys[i+1]!='[':
            continue
        close=i+3
        simple=keys[close]==']' and tokens[i+2].kind in ('id','number','hex')
        if storage.character_array and (not simple or not index_in_bounds(tokens[i+2], storage)):
            continue
        constant_index=False
        if not simple and i+6<len(tokens) and keys[i+3] in ('+','-') and keys[i+5]==']':
            capacity=variables[key].capacity
            if capacity is not None:
                from .capacities import CapacityConstants
                if constants is None:
                    constants=CapacityConstants(tokens)
                try:
                    constant_index=constants.expression(i+2,i+5)<=capacity
                except ValueError:
                    pass
                if constant_index:
                    close=i+5
        if not (simple or constant_index):
            if (not storage.character_array and storage.capacity is not None
                    and i>0 and i+7<len(tokens) and keys[i-1] in starts
                    and tokens[i+2].kind=='id' and keys[i+3]=='+'
                    and tokens[i+4].kind in ('number','hex') and keys[i+5:i+7]==[']','=']):
                parsed = ordinal(tokens,i+7)
                if parsed is not None and parsed[1]<len(tokens) and keys[parsed[1]] in ends:
                    from .capacities import CapacityConstants
                    if constants is None:
                        constants = CapacityConstants(tokens)
                    try:
                        constants.expression(i+4,i+5)
                    except ValueError:
                        pass
                    else:
                        if checked_byte(i+2):
                            value,stop = parsed
                            edits.extend(((tokens[i].start,tokens[i].start,'MikroStrings.__APCStringByteEquals('),
                                          (tokens[i+1].start,tokens[i+1].end,',System.LongWord('),
                                          (tokens[i+2].end,tokens[i+2].end,')'),
                                          (tokens[i+5].start,tokens[i+5].end,','),
                                          (tokens[i+6].start,tokens[i+6].end,''),
                                          (tokens[i+7].start,tokens[i+7].end,str(value)),
                                          (tokens[stop-1].end,tokens[stop-1].end,')')))
                            edits.extend((token.start,token.end,'') for token in tokens[i+8:stop])
                            handled.add(tokens[i+7].start)
                            continue
            # The native Copy terminator uses a signed 16-bit index. Only
            # the observed Integer-Word+1 form on an open string is handled.
            if (variables[key].parameter and i+11<len(tokens) and i and keys[i-1] in ('begin',';','then','else','do')
                    and keys[i+3]=='-' and keys[i+5:i+10]==['+','1',']',':=','#']
                    and keys[i+10]=='0' and keys[i+11] in (';','end','else') and ordinal(tokens,i+9)==(0,i+11)
                    and copy_terminator_types(module,i)):
                edits.append((tokens[i+2].start,tokens[i+2].start,'System.SmallInt('))
                edits.append((tokens[i+6].end,tokens[i+6].end,')'))
                edits.extend(replacement(tokens,i+9,0,i+11))
                handled.add(tokens[i+9].start)
            continue
        op=keys[close+1]
        value_start = close + 2
        if (op == ':=' and not storage.character_array and not storage.readonly
                and i and keys[i-1] in BYTE_STORE_START and keys[value_start:value_start+2] == ['char','(']):
            from .sbit_calls import argument_spans
            args = argument_spans(keys, value_start+1)
            if len(args) == 1 and args[0][1]+1 < len(keys) and keys[args[0][1]+1] in BYTE_STORE_END:
                if char_cast_ranges is None:
                    from .sbit_bindings import named_with_scopes
                    char_cast_ranges = (named_with_scopes(module) if builtin_byte(module, project, ('char',))
                                        else [(0, len(keys))])
                    if char_cast_ranges is None:
                        char_cast_ranges = [(0, len(keys))]
                if not any(start <= i <= stop for start, stop in char_cast_ranges):
                    first, last = tokens[value_start], tokens[args[0][1]]
                    edits.extend(((first.start, first.start, 'System.Byte('), (last.end, last.end, ')')))
                    continue
        if (storage.character_array and op=='-' and i and keys[i-1] in (':=','(')
                and close+2<len(tokens) and tokens[close+2].kind=='literal'):
            parsed = ordinal(tokens,close+2)
            if parsed is not None and parsed[1]<len(tokens) and keys[parsed[1]] in ends | {'+','-'}:
                value,end = parsed
                edits.append((tokens[i].start,tokens[i].start,'System.Ord('))
                edits.append((tokens[close].end,tokens[close].end,')'))
                edits.append((tokens[close+2].start,tokens[end-1].end,str(value)))
                handled.add(tokens[close+2].start)
                buffer_elements.add(i)
        if (op in relations or (op==':=' and not storage.character_array)) and close+2<len(tokens):
            parsed=ordinal(tokens,close+2)
            before=keys[i-1] if i else ''
            allowed_before={'begin',';','then','else','do'} if op==':=' else starts
            if parsed is not None and before in allowed_before:
                value,end=parsed
                complete = byte_store_value(keys,end) if op==':=' else end<len(tokens) and keys[end] in ends
                if (op==':=' and not complete and end+2<len(keys) and keys[end]=='+'
                        and tokens[end+1].kind=='id' and keys[end+2] in BYTE_STORE_END):
                    complete = checked_byte(end+1)
                if complete:
                    edits.extend(replacement(tokens,close+2,value,end));handled.add(tokens[close+2].start)
                    if storage.character_array:
                        buffer_elements.add(i)
        # A literal can also be the left operand, e.g. '0' <= value[i].
        if i>=3 and keys[i-1] in relations and keys[close+1] in ends:
            for start in [i-2,i-3]:
                parsed=ordinal(tokens,start)
                if parsed is None:continue
                value,end=parsed
                if end==i-1 and start>0 and keys[start-1] in starts:
                    edits.extend(replacement(tokens,start,value,end));handled.add(tokens[start].start)
                    if storage.character_array:
                        buffer_elements.add(i)
    return edits,handled,buffer_elements
