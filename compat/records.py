"""Bounded named record fields and typed, side-effect-free dotted accesses.

Plain WITH initialization can be proved from a local direct record declaration.
Unresolved string field names stay guarded by the string adapter.
"""
from .capacities import CapacityConstants


def parameter_regions(tokens):
    keys=[t.text.lower() for t in tokens]
    regions=[]
    for i,key in enumerate(keys):
        if key not in ('procedure','function','operator') or i+2>=len(keys) or keys[i+2]!='(': continue
        depth,first=1,i+3
        for j in range(first,len(keys)):
            if keys[j]=='(': depth+=1
            if keys[j]==')': depth-=1
            if depth==0 or (depth==1 and keys[j]==';'):
                regions.append((first,j,keys[first]=='var'))
                first=j+1
            if depth==0: break
    return regions


def field_spans(tokens,start,end):
    """Field/type spans in a named record, including bounded variant branches.

    The compiler validates selector types, labels and ABI. This parser only
    resolves unique field names; it never chooses an active variant at runtime.
    """
    keys=[t.text.lower() for t in tokens]
    spans=[]
    def fields(j,terminator,depth=0):
        if depth>16:raise ValueError('Record variant nesting exceeds adapter bound')
        while j<end and keys[j]!=terminator:
            if keys[j]=='case':return variants(j,terminator,depth)
            names=[]
            while j<end and tokens[j].kind=='id':
                names.append(j);j+=1
                if j>=end or keys[j]!=',':break
                j+=1
            if not names or j>=end or keys[j]!=':':raise ValueError('Field declaration expected')
            first=j+1;j=first;parens=brackets=0
            while j<end:
                key=keys[j]
                if not parens and not brackets and key in (';',terminator):break
                if key=='(':parens+=1
                if key==')':parens-=1
                if key=='[':brackets+=1
                if key==']':brackets-=1
                if parens<0 or brackets<0:raise ValueError('Unbalanced field type')
                j+=1
            if first==j or parens or brackets:raise ValueError('Incomplete field type')
            spans.append((names,first,j))
            if j<end and keys[j]==';':j+=1
        return j
    def variants(j,terminator,depth):
        j+=1
        if j>=end or tokens[j].kind!='id':raise ValueError('Variant selector expected')
        selector=j;j+=1
        if j<end and keys[j]==':':
            first=j+1
            if first+1>=end or tokens[first].kind!='id' or keys[first+1]!='of':raise ValueError('Named selector type expected')
            spans.append(([selector],first,first+1));j=first+1
        if j>=end or keys[j]!='of':raise ValueError('Variant OF expected')
        j+=1;branches=0
        while j<end and keys[j]!=terminator:
            label=j
            while j<end and keys[j]!=':':
                if keys[j] in ('(',')',';','end','case'):raise ValueError('Invalid variant label')
                j+=1
            if j==label or j+1>=end or keys[j+1]!='(':raise ValueError('Variant fields expected')
            j=fields(j+2,')',depth+1)
            if j>=end or keys[j]!=')':raise ValueError('Unclosed variant')
            j+=1;branches+=1
            if j<end and keys[j]==';':j+=1
            elif j<end and keys[j]!=terminator:raise ValueError('Variant separator expected')
        if not branches:raise ValueError('Empty variant part')
        return j
    if fields(start+1,'end')!=end:raise ValueError('Unexpected record terminator')
    return spans


def record_definitions(tokens, aliases, char_aliases=(), *, string_arrays=None):
    from .chararrays import char_arrays
    keys=[t.text.lower() for t in tokens]
    constants=CapacityConstants(tokens)
    char_positions=char_arrays(tokens)
    string_arrays=string_arrays or {}
    result=[]
    for start,key in enumerate(keys):
        if key!='record' or start<2:continue
        packed=keys[start-1]=='packed'
        equals=start-2 if packed else start-1
        if equals<1 or keys[equals]!='=' or tokens[equals-1].kind!='id':continue
        depth,end=1,start+1
        while end<len(keys):
            if keys[end]=='record': depth+=1
            if keys[end]=='end': depth-=1
            if depth==0: break
            end+=1
        fields,edits={},[]
        valid=end<len(keys)
        try:spans=field_spans(tokens,start,end) if valid else []
        except ValueError:valid=False;spans=[]
        for indices,first,stop in spans:
            names=[keys[i] for i in indices]
            type_keys=keys[first:stop]
            if not type_keys: valid=False;break
            descriptor=None
            array_spec=string_arrays.get((keys[equals-1],names[0])) if len(names)==1 else None
            if array_spec is not None:
                lower,upper,capacity=array_spec
                expected=f'array [ {lower} .. {upper} ] of string [ {capacity} ]'.split()
                if type_keys!=expected:
                    valid=False;break
                descriptor=('string_array',capacity,lower,upper)
                edits.append((tokens[first].start,tokens[stop-1].end,
                              f'array[{lower}..{upper}] of array[0..{capacity}] of System.Byte'))
            elif type_keys[0]=='string':
                try: capacity,close=constants.string_capacity(first)
                except ValueError: valid=False;break
                if close!=stop-1: valid=False;break
                descriptor=('string',capacity)
                edits.append((tokens[first].start,tokens[close].end,f'array[0..{capacity}] of System.Byte'))
            elif first in char_positions:
                capacity,close,lower=char_positions[first]
                if capacity is None or close!=stop-1:valid=False;break
                descriptor=('char_array',capacity,lower)
                edits.append((tokens[first].start,tokens[close].end,f'array[{lower}..{lower+capacity}] of System.Byte'))
            elif any(first<c<stop for c in char_positions):
                valid=False;break
            elif len(type_keys)==1 and type_keys[0] in char_aliases:
                spec=char_aliases[type_keys[0]]
                if spec is None:valid=False;break
                descriptor=('char_array',*spec)
            elif len(type_keys)==1 and type_keys[0] in aliases:
                capacity=aliases[type_keys[0]]
                if capacity is None or not 1<=capacity<=65534: valid=False;break
                descriptor=('string',capacity)
            elif any(k in ('record','case','procedure','function','string') or k in aliases for k in type_keys):
                valid=False;break
            elif len(type_keys)==1 and tokens[first].kind=='id':
                descriptor=('named',type_keys[0])
            else: descriptor=('other',tuple(type_keys))
            for name in names:
                if name in fields: valid=False;break
                fields[name]=descriptor
        # Empty string cannot be a Pascal field name. Preserve declaration
        # structure so equal field maps with different packing/overlays/order
        # cannot accidentally unify across modules.
        if valid:fields['']=('layout',packed,tuple(keys[start+1:end]))
        result.append({'name':keys[equals-1],'start':start,'end':end,
                       'packed':packed,
                       'fields':fields if valid else None,'edits':edits if valid else [],
                       'references':set(keys[start+1:end]),
                       'directString':any(k=='string' or k in aliases or k in char_aliases for k in keys[start+1:end]) or any(start<c<end for c in char_positions)})
    return result


def collect_records(token_sets, aliases, initial=(), char_aliases=(), *, string_arrays=None):
    definitions=[d for tokens in token_sets for d in record_definitions(tokens,aliases,char_aliases,string_arrays=string_arrays)]
    active=set(dict(initial)) | {d['name'] for d in definitions if d['directString'] or d['packed']}
    while True:
        expanded=active | {d['name'] for d in definitions if d['references'] & active}
        if expanded==active: break
        active=expanded
    records=dict(initial)
    for d in definitions:
        name=d['name']
        if name not in active: continue
        if name in records and records[name]!=d['fields']: records[name]=None
        else: records[name]=d['fields']
    return records


def imported_real_with_fields(module, first, end, declarations, project):
    """Resolve simple Real assignments on one directly imported record."""
    from .const_pointers import enum_declarations
    from .ram_scopes import ScalarScopes
    from .record_members import public_ordinary_storage, public_plain_record
    from .sbit_bindings import public_names

    if project is None:
        return None
    tokens, keys = module.tokens,module.keys
    units = {dependency for dependency,position in module.imports if position<first}
    imports = []
    for dependency in units:
        owners = [owner for owner in project.modules if owner.is_unit and owner.name==dependency]
        if len(owners)!=1:
            return None
        owner, = owners
        imports.append((owner,public_names(owner)))

    def declared_owner(name):
        matches = [owner for owner,names in imports if name in names]
        return matches[0] if len(matches)==1 and name not in declarations else None

    root = keys[first]
    owner = declared_owner(root)
    binding = public_plain_record(owner,root,'real',project) if owner is not None else None
    if binding is None:
        return None
    _, record = binding
    fields = record['fields']
    if record['directString'] or any({'real','system'}.intersection(names) for _,names in imports):
        return None

    def unsupported(_index, _message):
        raise ValueError

    scopes = {}

    def read_real(name):
        source = declared_owner(name)
        if source is None or name in fields:
            return False
        if source.name not in scopes:
            try:
                scopes[source.name] = ScalarScopes(source,{'real':'real'},unsupported)
            except ValueError:
                return False
        scope = scopes[source.name]
        declared = scope.names.get(name, ())
        if len(declared)!=1:
            return False
        value, = declared
        if (value.kind!='real' or not public_ordinary_storage(source,value)
                or {'real','system'}.intersection(scope.names)
                or any(source.keys[j] in (name,'real','system') for j in enum_declarations(source))):
            return False
        for dependency, _ in source.imports:
            owners = [unit for unit in project.modules if unit.is_unit and unit.name==dependency]
            if len(owners)!=1 or {'real','system'}.intersection(public_names(owners[0])):
                return False
        return True

    field_positions = set()
    field_names = set()
    assignment = first+3
    for width in (3,3,1,1):
        stop = assignment+2+width
        name = keys[assignment]
        if (stop>end or name in field_names or fields.get(name)!=('named','real')
                or keys[assignment+1]!=':=' or not read_real(keys[assignment+2])):
            return None
        if width==3 and (keys[assignment+3]!='+' or not read_real(keys[assignment+4])):
            return None
        if stop<end and keys[stop]!=';':
            return None
        field_names.add(name)
        field_positions.add(tokens[assignment].start)
        assignment = stop+1
    return field_positions if assignment in (end,end+1) else None


def plain_with_fields(tokens, keys, path, definitions, records, positions, project=None, approved_with=None,
                      *, local_owner=None, hidden_locals=frozenset()):
    """Prove field ownership and bounded assignments to direct records."""
    from .callback_project import Module
    from .const_pointers import enum_declarations
    from .frontend import CompatibilityError
    from .record_constants import RANGES
    from .scoped_aliases import declared_names
    from .with_scopes import approved_with_at, stable_pointer_with, structured_with_end

    module = Module(tokens, path)
    header_end = next((i for i,k in enumerate(keys)
                       if k in ('procedure','function','operator','begin','implementation')), len(keys))
    declarations = {}
    for i in declared_names(module) | enum_declarations(module):
        declarations.setdefault(keys[i], set()).add(i)
    local_records = {d['name']:d for d in definitions
                     if d['end']<header_end and d['name'] not in records
                     and d['fields'] is not None and not d['packed'] and not d['directString']
                     and 'case' not in d['references']}
    constants = CapacityConstants(tokens)
    field_positions = set()

    def fail(i, reason):
        raise CompatibilityError(path, tokens[i], 'MP016', 'WITH needs scoped record-field resolution: '+reason)

    def numeric(position):
        token = tokens[position]
        if token.kind=='number' and len(token.text)<=10:
            return int(token.text, 10)
        if token.kind=='hex' and len(token.text)<=10:
            return int(token.text[1:] if token.text.startswith('$') else token.text[2:], 16)
        return None

    def constant_value(first, stop, field_type):
        bound = 0 if field_type=='char' else RANGES.get(field_type, (0,0))[1]
        if stop-first==1:
            value = numeric(first)
            if value is not None:
                return 0<bound and value<=bound
            name = keys[first]
            local = constants.definitions.get(name, ())
            if len(local)!=1:
                return False
            index, _ = local[0]
            if index>=header_end or declarations.get(name)!={index}:
                return False
            if keys[index+1]==':':
                return keys[index+2:index+4]==[field_type,'=']
            try:
                return 0<bound and constants.name_value(name, (), first)<=bound
            except ValueError:
                return False
        if stop-first==3 and keys[first+1]=='*':
            left, right = numeric(first), numeric(first+2)
            return (0<bound and left is not None and right is not None
                    and max(left,right,left*right)<=min(bound,65535))
        return False

    # Resolve imports lazily. Simple literal assignments keep their previous
    # rules, while IF and copies both need proven ordinary scalar fields.
    imported = None
    comparison_types = {'byte', 'word'}
    copy_types = comparison_types | {'dword'}

    def checked_field(pos, record, target, allowed):
        from .sbit_bindings import public_names
        nonlocal imported

        name = keys[pos]
        field = record['fields'].get(name)
        if not field or field[0] != 'named' or field[1] not in allowed:
            fail(pos, 'expected a direct unsigned field of the WITH target')
        protected = allowed | {'system', record['name'], target}
        if module.name in protected or declarations.keys() & (allowed | {'system'}):
            fail(pos, 'expected unshadowed scalar types')
        if imported is None:
            imported = set()
            for dependency, _ in module.imports:
                units = [m for m in getattr(project, 'modules', ())
                         if m.is_unit and m.name == dependency]
                if len(units) != 1:
                    fail(pos, 'expected resolved direct imports')
                imported.update(public_names(units[0]))
        if imported & protected:
            fail(pos, 'target or scalar type conflicts with an import')
        sites = declarations.get(name, set())
        if local_owner is not None:
            # Only exact local declaration positions proven by stable_pointer_with.
            sites = sites - hidden_locals
        if (len(sites) != 1 or not record['start'] < next(iter(sites)) < record['end']
                or name == module.name or name in imported):
            fail(pos, 'expected an unshadowed field name')
        field_positions.add(tokens[pos].start)
        return field[1]

    def field_copy(pos, end, record, target):
        # The caller validates the delimiter after this three-token assignment.
        if pos+2 >= end or keys[pos+1] != ':=' or keys[pos+2] not in record['fields']:
            return False
        dest = checked_field(pos, record, target, copy_types)
        source = checked_field(pos+2, record, target, copy_types)
        if keys[pos] == keys[pos+2]:
            fail(pos+2, 'expected two distinct fields')
        if RANGES[source][1] > RANGES[dest][1]:
            fail(pos+2, 'field copy would narrow the source range')
        return True

    def simple_if(first, end, record, target):
        # One Byte/Word comparison, then one literal store or field copy per branch.
        def operand(pos, operators):
            if pos+2 >= end or keys[pos+1] not in operators:
                fail(pos, 'expected a direct field, operator and integer literal')
            kind = checked_field(pos, record, target, comparison_types)
            value = numeric(pos+2)
            if value is None or value > RANGES[kind][1]:
                fail(pos+2, 'expected an in-range integer literal for the field')
            return pos+3

        def branch(pos):
            block = pos < end and keys[pos] == 'begin'
            if block:
                pos += 1
            if field_copy(pos, end, record, target):
                pos += 3
            else:
                pos = operand(pos, (':=',))
            if block:
                if pos < end and keys[pos] == ';':
                    pos += 1
                if pos >= end or keys[pos] != 'end':
                    fail(pos, 'expected one assignment in the IF branch')
                pos += 1
            return pos

        pos = first+1
        grouped = keys[pos] == '('
        pos = operand(pos+int(grouped), ('=', '<>', '<', '<=', '>', '>='))
        if grouped:
            if pos >= end or keys[pos] != ')':
                fail(pos, 'expected closing parenthesis in IF condition')
            pos += 1
        if pos >= end or keys[pos] != 'then':
            fail(pos, 'expected THEN after the field comparison')
        pos = branch(pos+1)
        if pos < end and keys[pos] == 'else':
            pos = branch(pos+1)
        if pos < end and keys[pos] != ';':
            fail(pos, 'expected semicolon or end of WITH after IF')
        return pos+1

    for i in positions:
        scope = approved_with_at(approved_with,i)
        if scope is None and keys[i+2:i+3] == ['^']:
            scope = stable_pointer_with(tokens, keys, i, path)
        if scope is not None:
            field_positions.update(scope.field_positions)
            continue
        end = structured_with_end(tokens, keys, i)
        if end is None:
            fail(i, 'expected WITH Name DO BEGIN ... END')
        owners = declarations.get(keys[i+1], ())
        if not owners:
            imported = imported_real_with_fields(module,i+1,end,declarations,project)
            if imported is not None:
                field_positions.update(imported)
                continue
        if len(owners)!=1:
            fail(i+1, 'target must be one unshadowed module variable with verified assignments')
        owner, = owners
        # A local declaration is usable only for the exact pointer WITH
        # and object already verified in the enclosing routine.
        if ((owner>=header_end and local_owner != (i, owner)) or keys[owner+1:owner+2]!=[':']
                or keys[owner+3:owner+4]!=[';'] or keys[owner-1] not in ('var',';')):
            fail(i+1, 'target must be a direct module VAR declaration')
        section = next((keys[j] for j in range(owner-1,-1,-1) if keys[j] in ('var','const','type')),None)
        kind = keys[owner+2]
        record = local_records.get(kind)
        if section!='var' or record is None or declarations.get(kind)!={record['start']-2}:
            fail(i+1, 'target requires one locally declared plain record type')
        fields = record['fields']
        first = i+4
        while first<end:
            if keys[first] == 'if':
                first = simple_if(first, end, record, keys[i+1])
                continue
            stop = next((j for j in range(first,end) if keys[j]==';'),end)
            if stop == first+3 and field_copy(first, stop, record, keys[i+1]):
                first = stop+1
                continue
            field = fields.get(keys[first])
            if (field is None or field[0]!='named' or keys[first+1:first+2]!=[':=']
                    or not constant_value(first+2,stop,field[1])):
                fail(first, 'expected a direct field assignment from an integer or a matching local constant')
            field_positions.add(tokens[first].start)
            first = stop+1
    return field_positions


def split_record_formals(tokens, keys, path, bindings, names, fail):
    """Keep differently typed direct parameters tied to their own routines."""
    from .callback_project import Module
    from .const_pointers import enum_declarations
    from .ram_scopes import ScalarScopes

    def unsupported(_index, _reason):
        raise ValueError

    def ambiguous(name):
        fail(keys.index(name),'Record variable name also declares a different type')

    module = Module(tokens, path)
    type_names = {k:k for token,k in zip(tokens,keys) if token.kind=='id'}
    try:
        scopes = ScalarScopes(module, type_names, unsupported)
    except ValueError:
        ambiguous(min(names,key=keys.index))
    enums = {keys[i] for i in enum_declarations(module)}
    record_owners = {}
    for name in sorted(names,key=keys.index):
        candidates = scopes.names.get(name, ())
        if (name in enums or len(candidates)<2 or len({b.scope for b in candidates})!=len(candidates)
                or any(b.kind is None or b.storage not in ('var-parameter','value-parameter') for b in candidates)):
            ambiguous(name)
        record_owners[name] = {b.scope:scopes.bodies[b.scope][0] for b in candidates if b.kind==bindings[name]
                               and b.storage=='var-parameter' and b.scope in scopes.bodies}
        if not record_owners[name]:
            ambiguous(name)
    return scopes.owners, record_owners


def fixed_record_bindings(tokens, path, records, project, fixed_record, approved_with):
    """Bind record paths through a verified public absolute record."""
    from .callback_project import Module
    from .const_pointers import enum_declarations
    from .record_members import public_plain_record
    from .scoped_aliases import declared_names
    from .sbit_bindings import named_with_scopes, public_names

    if fixed_record is None or project is None:
        return {}
    owner_path, layout, _ = fixed_record
    module = Module(tokens,path)
    if any(key in ('class','object') for key in module.keys):
        return {}
    scopes = named_with_scopes(module,approved_with)
    if scopes is None:
        return {}
    locals_ = {module.keys[i] for i in declared_names(module) | enum_declarations(module)}
    if 'system' in locals_ or module.name == 'system':
        return {}
    imports = {}
    for dependency, position in module.imports:
        candidates = [m for m in project.modules if m.is_unit and m.name == dependency]
        if len(candidates) != 1:
            return {}
        source, = candidates
        imports[dependency] = source, not module.is_unit or module.public(position), public_names(source)
    owners = [entry for entry in imports.values() if entry[0].path == owner_path and entry[1]]
    if len(owners) != 1:
        return {}
    owner, _, exported = owners[0]
    roots = {key for i,key in enumerate(module.keys[:-2]) if key in exported and module.keys[i+1] == '.'
             and tokens[i+2].kind == 'id' and not (i and module.keys[i-1] in ('.','^'))}
    bindings = {}
    for name in roots-locals_:
        if sum(name in names for _,_,names in imports.values()) != 1:
            continue
        if any(module.keys[i] == name for first,last in scopes for i in range(first,last+1)):
            continue
        binding = public_plain_record(owner,name,'char',project,fixed_dtcm=True,dtcm_layout=layout)
        if binding is None:
            continue
        _, record = binding
        if records.get(record['name']) is not None:
            bindings[name] = record['name']
    return bindings


def record_crc_span(tokens, keys, path, project, start, field, kind, table, descriptor):
    """Recognize CRC16 of a verified record up to its trailing Word checksum."""
    from .callback_project import Module
    from .const_pointers import enum_declarations
    from .scoped_aliases import declared_names
    from .sbit_bindings import public_names

    if (start < 3 or keys[start-3:start] != ['crc161','(','@']
            or (start > 3 and keys[start-4] in ('.','^'))
            or descriptor[0] != 'char_array' or next(iter(table)) != keys[field]
            or list(table)[-2:] != ['crc16',''] or table['crc16'] != ('named','word')
            or keys[field+1:field+11] != ['[',str(descriptor[2]),']',',','sizeof','(',kind,')','-','2']
            or keys[field+11:field+12] != [')']):
        return False

    module = Module(tokens,path)
    protected = {'crc161','sizeof',kind}
    if module.name in protected or any(keys[i] in protected for i in declared_names(module) | enum_declarations(module)):
        return False
    providers = []
    for dependency, _ in module.imports:
        units = [unit for unit in project.modules if unit.is_unit and unit.name == dependency]
        if len(units) != 1:
            return False
        unit, = units
        providers.append((unit,public_names(unit)))
    routines = [unit for unit,names in providers if 'crc161' in names]
    if (len(routines) != 1 or routines[0].name != 'ucrc16'
            or sum(kind in names for _,names in providers) != 1
            or any('sizeof' in names for _,names in providers)):
        return False
    signature = 'function crc161 ( b : ^ byte ; size : word ) : word ;'.split()
    unit, = routines
    return sum(unit.public(i) and unit.keys[i:i+len(signature)] == signature
               for i in range(len(unit.keys))) == 1


def plain_packed_value(body):
    """Bounded packed parameter layout shared with the public source audit.

    Only flat, direct unsigned scalar fields. Larger records, aliases and
    overlays need separate verification of their copy and alignment rules.
    """
    widths = {'byte':1, 'word':2, 'dword':4}
    size = index = 0
    while index < len(body):
        if (index+2 >= len(body) or not body[index].isidentifier()
                or body[index+1] != ':' or body[index+2] not in widths):
            return False
        size += widths[body[index+2]]
        index += 3
        if index < len(body):
            if body[index] != ';':
                return False
            index += 1
    return 0 < size <= 16


def prepare_records(tokens,path,aliases,external_records=(),char_aliases=(),*,constant_names=(),project=None,approved_with=None,string_arrays=None,fixed_record=None):
    from .frontend import CompatibilityError,Token
    from .strings import declaration_names
    def fail(i,message): raise CompatibilityError(path,tokens[i],'MP016',message)
    if string_arrays:
        measured={kind for kind,_ in string_arrays}
        external_records={kind:fields for kind,fields in dict(external_records).items() if kind not in measured}
    records=collect_records([tokens],aliases,external_records,char_aliases,string_arrays=string_arrays)
    if not records: return tokens,[],set(),{},set(),set(),set()
    field_names={name for table in records.values() if table for name,kind in table.items() if kind[0] in ('string','char_array','string_array')}
    keys=[t.text.lower() for t in tokens]
    definitions=record_definitions(tokens,aliases,char_aliases,string_arrays=string_arrays)
    positions=[i for i,k in enumerate(keys) if k=='with']
    # Verified plain field assignments cannot refer to string record members
    # or a same-named string variable outside the WITH scope.
    ignored=plain_with_fields(tokens,keys,path,definitions,records,positions,project,approved_with) if positions else set()
    edits=[]
    for d in definitions:
        if d['name'] not in records: continue
        if records[d['name']] is None: fail(d['start'],'String-bearing record type is ambiguous or has an unsupported field layout')
        ignored.update(t.start for t in tokens[d['start']+1:d['end']])
        edits.extend(d['edits'])
    regions=parameter_regions(tokens)
    bindings,other={},set()
    for i,key in enumerate(keys):
        if key!=':' or tokens[i].start in ignored or i+1>=len(keys): continue
        names=declaration_names(tokens,i)
        if not names: continue
        kind=keys[i+1]
        if kind not in records:
            other.update(keys[n] for n in names)
            continue
        if records[kind] is None: fail(i+1,'String-bearing record type is ambiguous or unsupported')
        if len(names)==1 and tokens[names[0]].start in constant_names and keys[i+2:i+3]==['=']:
            continue  # Validated separately; never bind a read-only constant as mutable string storage.
        if i+2>=len(keys) or keys[i+2] not in (';',')'):
            fail(i+1,'Only direct record variable and var-parameter declarations are supported')
        region=next((r for r in regions if r[0]<=i<r[1]),None)
        if region and not region[2]:
            layout=records[kind].get('',())
            if layout[:2]!=('layout',True):
                fail(i+1,'String-bearing record parameters require var')
            if (region[0]!=names[0] or not plain_packed_value(layout[2])
                    or any(desc[0]!='named' for field,desc in records[kind].items() if field)):
                fail(i+1,'Packed value parameters require direct Byte/Word/DWord fields up to 16 bytes or var')
        if not region:
            section=next((keys[k] for k in range(names[0]-1,-1,-1)
                          if keys[k] in ('var','const','type','begin','implementation','end','procedure','function')),None)
            if section!='var': fail(i+1,'String-bearing records require direct variable declarations')
        for n in names:
            name=keys[n]
            if name in bindings and bindings[name]!=kind: fail(n,'Record variable name has conflicting types across scopes')
            bindings[name]=kind
    fixed_bindings = fixed_record_bindings(tokens,path,records,project,fixed_record,approved_with)
    bindings.update(fixed_bindings)
    conflicting=bindings.keys() & other
    owners,record_owners=split_record_formals(tokens,keys,path,bindings,conflicting,fail) if conflicting else ((),{})

    pointer_scopes=None
    pointer_types=None

    def pointed_type(root):
        nonlocal pointer_scopes,pointer_types
        if pointer_types is None:
            from .callback_project import Module
            from .record_members import named_pointer_scopes
            from .scoped_aliases import declared_names
            module=Module(tokens,path)
            fields={i for d in definitions for i in range(d['start'],d['end']+1)}
            pointer_scopes,pointer_types=named_pointer_scopes(module,declared_names(module)-fields)
        if not pointer_types:return None
        try:
            binding=pointer_scopes.resolve(root)
        except ValueError:
            return None
        alias=pointer_types.get(binding.kind)
        if alias is None:return None
        declaration,kind=alias
        if binding.declaration<=declaration or kind not in records:return None
        local=[d for d in definitions if d['name']==kind]
        if len(local)!=1:return None
        record,=local
        name_index=record['start']-(3 if record['packed'] else 2)
        if (record['end']>=declaration or record['fields']!=records[kind]
                or {b.declaration for b in pointer_scopes.names.get(kind,())}!={name_index}
                or pointer_scopes.owners[name_index]):
            return None
        return kind

    array_scopes=None
    record_roots=None

    def scoped_roots():
        nonlocal record_roots
        if record_roots is None:
            from .record_string_arrays import RecordStringArrays
            record_roots=RecordStringArrays(tokens,path,project,definitions,aliases,
                                            char_aliases,string_arrays,approved_with)
        return record_roots

    def has_string_selector(first):
        while keys[first+1:first+2]==['.'] and first+2<len(keys) and tokens[first+2].kind=='id':
            first+=2
            if keys[first] in field_names:
                return True
        return False

    merged,accesses,crc_addresses,typed_nonstring_members=[],{},set(),set()
    i=0
    while i<len(tokens):
        root=keys[i]
        if tokens[i].start in ignored or tokens[i].kind!='id' or (i and keys[i-1] in ('.','^')):
            merged.append(tokens[i]);i+=1;continue
        pointer=i+3<len(keys) and keys[i+1:i+3]==['^','.'] and keys[i+3] in field_names
        if pointer:
            kind=pointed_type(i)
            field=keys[i+3]
            descriptor=records[kind].get(field) if kind is not None else None
            if descriptor is None or descriptor[0]!='string':
                merged.append(tokens[i]);i+=1;continue
            j=i+3
            path_names=[root+'^',field]
            string_descriptor=descriptor
        elif (keys[i+1:i+2]==['['] and keys[i+3:i+5]==[']','.'] and i+5<len(keys)
              and keys[i+5] in field_names and tokens[i+2].kind in ('id','number','hex')):
            array=scoped_roots().lookup(root,i,i+2)
            if array is None or records.get(array[0])!=array[1]:
                merged.append(tokens[i]);i+=1;continue
            kind,fields=array
            j=i+5
            string_descriptor=fields.get(keys[j])
            if string_descriptor is None or string_descriptor[0] not in ('string','char_array'):
                merged.append(tokens[i]);i+=1;continue
            path_names=[f'{root}[{keys[i+2]}]',keys[j]]
        else:
            local_kind=bindings.get(root)
            if root in record_owners and i<=record_owners[root].get(owners[i],len(tokens)):
                local_kind=None
            kind=local_kind
            if kind is None and project is not None and has_string_selector(i):
                imported=scoped_roots().imported_record(root,i)
                if imported is not None and records.get(imported[0])==imported[1]:
                    kind=imported[0]
            if kind is None:
                merged.append(tokens[i]);i+=1;continue
            j=i
            path_names=[root]
            string_descriptor=None
        while string_descriptor is None and j+2<len(keys) and keys[j+1]=='.' and tokens[j+2].kind=='id':
            field=keys[j+2]
            table=records.get(kind)
            descriptor=table.get(field) if table else None
            if descriptor is None: break
            path_names.append(field);j+=2
            if descriptor[0] in ('string','char_array'): string_descriptor=descriptor;break
            if descriptor[0]=='string_array':
                if (keys[j+1:j+2]!=['['] or j+3>=len(keys) or keys[j+3]!=']'
                        or tokens[j+2].kind not in ('id','number','hex')):
                    fail(j,'Array of strings requires one direct, side-effect-free index')
                capacity,lower,upper=descriptor[1:]
                index=j+2
                if tokens[index].kind=='id':
                    from .callback_project import Module
                    from .ram_scopes import ScalarScopes

                    widths={name:name for name in ('byte','word','integer','longint','dword','longword')}
                    if array_scopes is None:
                        array_scopes=ScalarScopes(Module(tokens,path),widths,fail)
                    array_scopes.resolve(index)
                elif not lower<=CapacityConstants(tokens).expression(index,index+1)<=upper:
                    fail(index,'Literal string array index is out of bounds')
                path_names[-1]+=f'[{tokens[index].text}]'
                j+=3
                string_descriptor=('string',capacity)
                break
            if field in field_names:
                typed_nonstring_members.add(tokens[j].start)
            if descriptor[0]=='other':
                shape=descriptor[1]
                if (len(shape)!=8 or shape[:2]!=('array','[') or shape[3]!='..'
                        or shape[5:7]!=(']','of') or records.get(shape[7]) is None
                        or not all(bound.isascii() and bound.isdecimal() for bound in (shape[2],shape[4]))
                        or j+3>=len(keys) or keys[j+1]!='[' or keys[j+3]!=']'
                        or tokens[j+2].kind not in ('number','hex')):
                    break
                index=CapacityConstants(tokens).expression(j+2,j+3)
                if not int(shape[2])<=index<=int(shape[4]):
                    break
                path_names[-1]+=f'[{tokens[j+2].text}]'
                j+=3
                kind=shape[7]
                continue
            if descriptor[0]!='named' or descriptor[1] not in records: break
            kind=descriptor[1]
        if string_descriptor is None:
            merged.append(tokens[i]);i+=1;continue
        name='.'.join(path_names)
        if name in accesses and accesses[name]!=string_descriptor:
            fail(i,'A record string field name has conflicting types across scopes')
        accesses[name]=string_descriptor
        if root in fixed_bindings and not pointer and all('[' not in part for part in path_names):
            if record_crc_span(tokens,keys,path,project,i,j,kind,records[kind],string_descriptor):
                crc_addresses.add(tokens[i].start)
        first,last=tokens[i],tokens[j]
        merged.append(Token('id',name,first.start,last.end,first.line,first.column))
        i=j+1
    return merged,edits,ignored,accesses,field_names,crc_addresses,typed_nonstring_members
