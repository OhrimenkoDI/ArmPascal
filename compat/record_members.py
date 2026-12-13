"""Recognize ordinary members that need verified record types.

The adapter preserves these expressions. Numeric Length fields and raw byte
arrays can be verified through known named pointers as well as direct storage.
"""
import re
from .callback_project import Module
from .records import record_definitions,parameter_regions
from .scoped_aliases import declared_names
from .with_scopes import structured_with_end


def named_pointer_scopes(module, names):
    from .const_pointers import enum_declarations
    from .ram_scopes import ScalarScopes

    keys, tokens = module.keys, module.tokens
    declarations = names | enum_declarations(module)
    aliases = {}
    for i in names:
        if (keys[i+1:i+3]!=['=','^'] or i+4>=len(keys) or tokens[i+3].kind!='id'
                or keys[i+4]!=';' or keys[i-1] not in ('type',';')):
            continue
        if {j for j in declarations if keys[j]==keys[i]}!={i}:
            continue
        section=next((keys[j] for j in range(i-1,-1,-1) if keys[j] in ('type','const','var')),None)
        if section=='type':
            aliases[keys[i]]=(i,keys[i+3])
    if not aliases:
        return None,{}

    def unsupported(_index,_reason):
        raise ValueError

    try:
        scopes=ScalarScopes(module,{p:p for p in aliases},unsupported)
    except ValueError:
        return None,{}
    return scopes,{name:alias for name,alias in aliases.items() if not scopes.owners[alias[0]]}


def definitions(module):
    result=record_definitions(module.tokens,{})
    for item in result:
        item['nameIndex']=item['start']-(3 if item['packed'] else 2)
        boundary=max([0]+[i for i in range(item['start']) if module.keys[i]=='implementation'])
        item['moduleScope']=not any(k in ('procedure','function','operator','begin')
            for k in module.keys[boundary:item['nameIndex']])
    return result


def has_storage_modifier(owner, declaration):
    colon = declaration+1
    while owner.keys[colon]==',':
        colon += 2
    return owner.keys[colon+3:colon+4] in (['absolute'],['volatile'],['sfr'],['external'],['far'],['section'])


def public_ordinary_storage(owner, binding):
    return (not binding.scope and binding.storage=='module' and owner.public(binding.declaration)
            and not has_storage_modifier(owner,binding.declaration))


def ordinary_record_field(module, root, field, scalar_kind):
    """Resolve a direct field of a plain module record or VAR parameter."""
    return ordinary_record_members(module, root, (field,), scalar_kind)


def ordinary_record_members(module, root, members, scalar_kind, *, local_storage=False):
    """Resolve fields of a type declared in the same module as ordinary storage."""
    from .const_pointers import enum_declarations
    from .ram_scopes import ScalarScopes

    records = definitions(module)
    types = {record['name']:record['name'] for record in records}

    def unsupported(_index, _message):
        raise ValueError

    try:
        scopes = ScalarScopes(module,types,unsupported)
        variable = scopes.resolve(root)
    except ValueError:
        return None
    storage = ('module','local','var-parameter') if local_storage else ('module','var-parameter')
    if variable.storage not in storage or has_storage_modifier(module,variable.declaration):
        return None

    enums = {module.keys[i] for i in enum_declarations(module)}
    if enums.intersection({module.keys[root],scalar_kind,'system'}):
        return None
    type_name = variable.kind
    before = variable.declaration
    for index, member in enumerate(members):
        candidates = [record for record in records if record['name']==type_name]
        if len(candidates)!=1:
            return None
        record, = candidates
        if (not record['moduleScope'] or record['packed'] or record['end']>=before
                or record['fields'] is None or type_name in enums
                or {binding.declaration for binding in scopes.names.get(type_name,())}!={record['nameIndex']}):
            return None
        field = record['fields'].get(member.casefold())
        if index == len(members)-1:
            return field
        if not field or field[0]!='named':
            return None
        type_name = field[1]
        before = record['start']
    return None


def ordinary_record_byte_field(module, root, field):
    return ordinary_record_field(module,root,field,'byte')==('named','byte')


def public_plain_record(owner, name, scalar_kind, project, *, fixed_dtcm=False, dtcm_layout=None):
    """Resolve one public root and its locally declared record type."""
    from .const_pointers import enum_declarations
    from .ram_scopes import ScalarScopes
    from .sbit_bindings import public_names

    records = definitions(owner)
    types = {record['name']:record['name'] for record in records}

    def unsupported(_index, _message):
        raise ValueError

    try:
        scopes = ScalarScopes(owner,types,unsupported)
    except ValueError:
        return None
    candidates = scopes.names.get(name, ())
    if len(candidates)!=1:
        return None
    root, = candidates
    if root.kind is None or root.scope or root.storage!='module' or not owner.public(root.declaration):
        return None
    if fixed_dtcm:
        from .absolute_ram import TARGET, bind_absolute_ram

        modifier = root.declaration+4
        if owner.keys[modifier:modifier+1]!=['absolute']:
            return None
        _, _, covered, clears_record = bind_absolute_ram(owner.tokens, owner.path, TARGET, dtcm_layout=dtcm_layout)
        if not clears_record or owner.tokens[modifier].start not in covered:
            return None
    elif not public_ordinary_storage(owner,root):
        return None
    candidates = [record for record in records if record['name']==root.kind]
    if len(candidates)!=1:
        return None
    record, = candidates
    type_index = record['nameIndex']
    if (not record['moduleScope'] or not owner.public(type_index) or record['packed']
            or record['end']>=root.declaration or not record['fields']):
        return None
    if {binding.declaration for binding in scopes.names.get(root.kind,())}!={type_index}:
        return None
    reserved = {scalar_kind, 'system'}
    protected = reserved | {name, root.kind}
    if reserved.intersection(scopes.names) or any(owner.keys[i] in protected for i in enum_declarations(owner)):
        return None
    for dependency, _ in owner.imports:
        sources = [unit for unit in project.modules if unit.is_unit and unit.name==dependency]
        if len(sources)!=1 or reserved.intersection(public_names(sources[0])):
            return None
    return root.declaration, record


def named_array_element(owner, record, field, index):
    """Resolve the element type of a local named array at a bounded literal index."""
    from .capacities import CapacityConstants
    from .const_pointers import enum_declarations

    if field is None:
        return None
    if field[0]=='other':
        keys = field[1]
        if (len(keys)==8 and keys[:2]==('array','[') and keys[3]=='..' and keys[5:7]==(']','of')
                and all(re.fullmatch(r'[0-9]{1,10}', bound) for bound in (keys[2],keys[4]))
                and re.fullmatch(r'[a-z_][a-z0-9_]*',keys[7]) and int(keys[2])<=index<=int(keys[4])):
            return keys[7]
        return None
    alias = field[1] if field[0]=='named' else None
    if alias is None:
        return None
    matches = [i for i in declared_names(owner) | enum_declarations(owner) if owner.keys[i]==alias]
    if len(matches)!=1:
        return None
    declaration, = matches
    keys = owner.keys
    if (not owner.public(declaration) or declaration>=record['start']
            or keys[declaration+1:declaration+4]!=['=','array','[']):
        return None
    first = declaration+4
    end = next((i for i in range(first,len(keys)) if keys[i] in (']',';')),None)
    if (end is None or keys[end:end+2]!=[']','of'] or keys[end+3:end+4]!=[';']
            or owner.tokens[end+2].kind!='id'):
        return None
    ranges = [i for i in range(first,end) if keys[i]=='..']
    if len(ranges)!=1:
        return None
    split, = ranges
    constants = CapacityConstants(owner.tokens)
    try:
        lower = constants.expression(first,split)
        upper = constants.expression(split+1,end)
    except ValueError:
        return None
    return keys[end+2] if lower<=index<=upper else None


def public_record_field(owner, name, members, scalar_kind, project, *, fixed_dtcm, array_index=None,
                        dtcm_layout=None, indexed_member=None):
    """Resolve a named scalar through plain records in a public root."""
    from .const_pointers import enum_declarations
    from .sbit_bindings import public_names

    binding = public_plain_record(owner, name, scalar_kind, project, fixed_dtcm=fixed_dtcm,
                                  dtcm_layout=dtcm_layout)
    if binding is None:
        return None
    root, record = binding
    record_owner = owner
    selectors = list(members)
    if indexed_member is not None:
        position, element = indexed_member
        if not 0 <= position < len(members)-1 or array_index is not None:
            return None
        selectors[position] = f'{members[position]}[{element}]'
    if len(members) > 1:
        for position, member in enumerate(members[:-1]):
            field = record['fields'].get(member.casefold())
            if indexed_member is not None and position == indexed_member[0]:
                type_name = named_array_element(record_owner, record, field, indexed_member[1])
            else:
                type_name = field[1] if field and field[0]=='named' else None
            if type_name is None:
                return None
            type_owner = record_owner
            local_names = declared_names(record_owner) | enum_declarations(record_owner)
            if dtcm_layout is not None and not any(record_owner.keys[i] == type_name for i in local_names):
                # The verified layout can use a public record from an interface USES unit.
                imports = {dependency for dependency, position in record_owner.imports
                           if record_owner.public(position)}
                owners = [source for source in project.modules
                          if source.is_unit and source.name in imports and type_name in public_names(source)]
                if len(owners) != 1:
                    return None
                type_owner, = owners
                protected = {scalar_kind, 'system'}
                if any(type_owner.keys[i] in protected
                       for i in declared_names(type_owner) | enum_declarations(type_owner)):
                    return None
                for dependency, position in type_owner.imports:
                    if not type_owner.public(position):
                        continue
                    sources = [source for source in project.modules
                               if source.is_unit and source.name == dependency]
                    if len(sources) != 1 or protected.intersection(public_names(sources[0])):
                        return None
            candidates = [child for child in definitions(type_owner) if child['name'] == type_name]
            if len(candidates) != 1:
                return None
            child, = candidates
            type_index = child['nameIndex']
            declarations = declared_names(type_owner) | enum_declarations(type_owner)
            if (not child['moduleScope'] or not type_owner.public(type_index)
                    or child['packed'] or not child['fields']
                    or (type_owner is record_owner and child['end'] >= record['start'])
                    or {j for j in declarations if type_owner.keys[j] == type_name} != {type_index}):
                return None
            record_owner, record = type_owner, child
    field = record['fields'].get(members[-1].casefold())
    code = '.'.join((owner.tokens[1].text, owner.tokens[root].text, *selectors))
    if array_index is not None:
        if not fixed_dtcm and field and field[0]=='other':
            keys = field[1]
            if (len(keys)==8 and keys[:2]==('array','[') and keys[3]=='..'
                    and keys[5:]==(']','of',scalar_kind)
                    and all(re.fullmatch(r'[0-9]{1,10}', bound) for bound in (keys[2],keys[4]))):
                return f'{code}[{array_index}]' if int(keys[2])<=array_index<=int(keys[4]) else None
        return f'{code}[{array_index}]' if named_array_element(record_owner,record,field,array_index)==scalar_kind else None
    return code if field==('named',scalar_kind) else None


def public_scalar_array_field(owner, name, field, kind, project):
    """Prove a named scalar field in public ordinary array storage."""
    from .const_pointers import enum_declarations
    from .ram_scopes import ScalarScopes
    from .sbit_bindings import public_names

    def unsupported(_index, _message):
        raise ValueError

    records = definitions(owner)
    try:
        scopes = ScalarScopes(owner, {record['name']: record['name'] for record in records}, unsupported)
    except ValueError:
        return None
    roots = scopes.names.get(name, ())
    if len(roots) != 1 or not public_ordinary_storage(owner, roots[0]):
        return None
    declaration = roots[0].declaration
    keys = owner.keys
    if (keys[declaration + 1:declaration + 4] != [':', 'array', '[']
            or keys[declaration + 5:declaration + 6] != ['..']
            or keys[declaration + 7:declaration + 9] != [']', 'of']
            or keys[declaration + 10:declaration + 11] != [';']):
        return None
    section = next((key for key in reversed(keys[:declaration])
                    if key in ('var', 'threadvar', 'const', 'type')), None)
    following = declaration + 11
    next_declaration = (following + 1 < len(keys) and owner.tokens[following].kind == 'id'
                        and keys[following + 1] in (':', ','))
    if (section != 'var' or following >= len(keys)
            or not (next_declaration or keys[following] in ('var', 'type', 'const', 'procedure',
                                                           'function', 'implementation', 'end'))):
        return None
    bounds = (keys[declaration + 4], keys[declaration + 6])
    if not all(re.fullmatch(r'[0-9]{1,10}', bound) for bound in bounds):
        return None
    lower, upper = map(int, bounds)
    if not lower <= upper <= 0x7FFFFFFF:
        return None
    type_name = keys[declaration + 9]
    candidates = [record for record in records if record['name'] == type_name]
    if len(candidates) != 1:
        return None
    record, = candidates
    type_index = record['nameIndex']
    if (not record['moduleScope'] or not owner.public(type_index) or record['packed']
            or record['end'] >= declaration or record['fields'] is None
            or {binding.declaration for binding in scopes.names.get(type_name, ())} != {type_index}
            or record['fields'].get(field.casefold()) != ('named', kind)):
        return None
    reserved = {kind, 'system'}
    protected = reserved | {name, type_name}
    if reserved.intersection(scopes.names) or any(keys[i] in protected for i in enum_declarations(owner)):
        return None
    for dependency, _ in owner.imports:
        sources = [unit for unit in project.modules if unit.is_unit and unit.name == dependency]
        if len(sources) != 1 or reserved.intersection(public_names(sources[0])):
            return None
    return owner.tokens[declaration].text, lower, upper


def public_dword_member(owner, name, field, project):
    binding = public_plain_record(owner,name,'dword',project)
    if binding is None:
        return None
    index, record = binding
    if record['fields'].get(field)!=('named','dword'):
        return None
    return f'{owner.tokens[1].text}.{owner.tokens[index].text}.{field}'


def inline_byte_array_bounds(field):
    if field is None or field[0]!='other':
        return None
    shape = field[1]
    if (len(shape)!=8 or shape[:2]!=('array','[') or shape[3]!='..'
            or shape[5:]!=(']','of','byte')
            or not all(re.fullmatch(r'[0-9]{1,5}', bound) for bound in (shape[2],shape[4]))):
        return None
    lower, upper = int(shape[2]), int(shape[4])
    return (lower,upper) if lower<=upper<=65534 else None


def allowed_members(tokens,path,project=None,*,include_length=False,raw_byte_names=(),ordinary_word_fields=(),
                    var_integer_byte_fields=None, char_fields=(), inline_byte_fields=None):
    ordinary_word_fields = set(ordinary_word_fields)
    char_fields = set(char_fields)
    var_integer_byte_fields = var_integer_byte_fields or {}
    inline_byte_fields = inline_byte_fields or {}
    candidates=[i for i,t in enumerate(tokens) if i>=2 and t.kind=='id'
                and tokens[i-1].text=='.' and
                (t.start in ordinary_word_fields or t.start in var_integer_byte_fields or t.start in char_fields or
                 t.start in inline_byte_fields or
                 (t.text.lower() in raw_byte_names if raw_byte_names else
                  re.fullmatch(r'b\d+',t.text.lower()) or (include_length and t.text.lower()=='length')))]
    if not candidates:return set()
    module=Module(tokens,path);keys=module.keys
    if any(k in ('class','object') for k in keys):return set()
    with_spans=[(i,structured_with_end(tokens,keys,i)) for i,k in enumerate(keys) if k=='with']
    if any(end is None for _,end in with_spans):return set()
    layouts={}

    def module_layout(owner):
        if id(owner) not in layouts:
            records=definitions(owner)
            fields={i for d in records for i in range(d['start'],d['end']+1)}
            layouts[id(owner)]=(records,declared_names(owner)-fields,fields)
        return layouts[id(owner)]

    records,names,ignored=module_layout(module)
    imported=[];imports_known=True
    for dependency,position in module.imports:
        owners=[m for m in getattr(project,'modules',[]) if m.is_unit and m.name==dependency]
        if len(owners)!=1:imports_known=False;continue
        owner=owners[0]
        available=module.boundary if module.is_unit and not module.public(position) else 0
        imported.append((owner,available))

    def resolve(kind):
        local=[d for d in records if d['name']==kind]
        local_names={i for i in names if keys[i]==kind}
        if local:
            if len(local)!=1:return None
            d=local[0]
            if not d['moduleScope'] or local_names!={d['nameIndex']} or d['fields'] is None:return None
            return d,module,d['end']
        if local_names or not imports_known:return None
        bindings={};available=[]
        for owner,start in imported:
            owner_layouts,owner_names,_=module_layout(owner)
            named=[i for i in owner_names if owner.public(i) and owner.keys[i]==kind]
            if not named:continue
            exported=[d for d in owner_layouts if d['name']==kind and owner.public(d['nameIndex'])]
            if len(named)!=1 or len(exported)!=1:return None
            d=exported[0]
            if named[0]!=d['nameIndex'] or not d['moduleScope'] or d['fields'] is None:return None
            bindings[(owner.name,d['nameIndex'])]=(d,owner);available.append(start)
        if len(bindings)!=1:return None
        record,owner=next(iter(bindings.values()))
        return record,owner,min(available)

    def terminal_member(record,owner,segments):
        layouts,declared,_=module_layout(owner)
        for field in segments[:-1]:
            descriptor=record['fields'].get(field)
            if descriptor is None or descriptor[0]!='named':return None,record
            kind=descriptor[1]
            named={i for i in declared if owner.keys[i]==kind}
            children=[d for d in layouts if d['name']==kind]
            if len(children)!=1:return None,record
            child,=children
            if (named!={child['nameIndex']} or not child['moduleScope']
                    or child['fields'] is None or child['end']>=record['nameIndex']):return None,record
            record=child
        return record['fields'].get(segments[-1]),record

    def raw_byte_array(descriptor,record,owner):
        from .capacities import CapacityConstants
        if descriptor is None or descriptor[0]!='named':return False
        _,declared,_=module_layout(owner)
        declared_type=[i for i in declared if owner.keys[i]==descriptor[1]]
        if len(declared_type)!=1 or any(owner.keys[i]=='byte' for i in declared):return False
        declaration,=declared_type
        k=owner.keys
        boundary=max((i for i in range(declaration) if k[i]=='implementation'),default=0)
        section=next((k[i] for i in range(declaration-1,boundary,-1) if k[i] in ('type','const','var')),None)
        if (declaration>=record['nameIndex'] or k[declaration+1:declaration+4]!=['=','array','[']
                or section!='type' or {'procedure','function','operator','begin'}.intersection(k[boundary:declaration])):
            return False
        start=declaration+2
        close=next((i for i in range(start+2,len(k)) if k[i] in (']',';')),len(k))
        if k[close:close+4]!=[']','of','byte',';'] or close>=record['nameIndex']:return False
        constants=CapacityConstants(owner.tokens)
        try:
            if '..' in k[start+2:close]:
                dots=k.index('..',start+2,close)
                lower=constants.expression(start+2,dots)
                upper=constants.expression(dots+1,close)
                return 1<=upper-lower+1<=65534
            constants.string_capacity(start)
        except ValueError:
            return False
        return True

    def verified_member(record,owner,segments,raw):
        from .record_constants import RANGES
        descriptor,record=terminal_member(record,owner,segments)
        if raw:return raw_byte_array(descriptor,record,owner)
        return (descriptor is not None and descriptor[0]=='named'
                and descriptor[1] in RANGES and descriptor[1]!='char')

    pointer_scopes=None
    pointer_types=None

    def pointer_record(root):
        nonlocal pointer_scopes,pointer_types
        if pointer_types is None:
            pointer_scopes,pointer_types=named_pointer_scopes(module,names)
        if not pointer_types:return None
        try:
            binding=pointer_scopes.resolve(root)
        except ValueError:
            return None
        alias=pointer_types.get(binding.kind)
        if alias is None:return None
        declaration,kind=alias
        if binding.declaration<=declaration:return None
        resolved=resolve(kind)
        if resolved is None or declaration<resolved[2]:return None
        return resolved

    from .strings import declaration_names
    regions=parameter_regions(tokens);bindings={}
    word_storage=set()
    word_shadowed=ordinary_word_fields and any(keys[n]=='word' for n in names)
    for i,key in enumerate(keys[:-2]):
        if key!=':' or i in ignored:continue
        declared=declaration_names(tokens,i)
        if not declared:continue
        region=next((r for r in regions if r[0]<=i<r[1]),None)
        section=next((keys[k] for k in range(declared[0]-1,-1,-1)
            if keys[k] in ('var','const','type','begin','end','implementation','procedure','function','operator')),None)
        direct=(tokens[i+1].kind=='id' and keys[i+2] in (';',')')
                and ((region is not None and region[2]) or (region is None and section=='var')))
        for n in declared:
            bindings.setdefault(keys[n],[]).append((n,keys[i+1] if direct else None))
        if (ordinary_word_fields and direct and region is None
                and keys[i+3:i+4] not in (['absolute'],['volatile'],['sfr'],['far'])):
            word_storage.update(declared)
    integer_widths = {'word':2, 'integer':2, 'dword':4, 'longint':4}
    var_scopes = None
    if var_integer_byte_fields and imports_known:
        from .const_pointers import enum_declarations
        from .ram_scopes import ScalarScopes
        from .sbit_bindings import public_names

        protected = set(integer_widths)
        if (not protected.intersection(keys[n] for n in names | enum_declarations(module))
                and all(not protected.intersection(public_names(owner)) for owner,_ in imported)):
            def unsupported(_index, reason):
                raise ValueError(reason)
            types = {kind:kind for rows in bindings.values() for _,kind in rows if kind}
            try:
                var_scopes = ScalarScopes(module,types,unsupported)
            except ValueError:
                pass

    char_exports = ()
    char_shadowed = False
    if char_fields:
        from .const_pointers import enum_declarations
        from .sbit_bindings import public_names

        char_names = {'char','system'}
        char_shadowed = bool(char_names.intersection(keys[n] for n in names | enum_declarations(module)))
        char_exports = [(owner, available, public_names(owner)) for owner, available in imported]

    inline_scopes = None
    if inline_byte_fields:
        from .ram_scopes import ScalarScopes

        def unsupported(_index, reason):
            raise ValueError(reason)

        types = {kind:kind for rows in bindings.values() for _,kind in rows if kind}
        try:
            inline_scopes = ScalarScopes(module,types,unsupported)
        except ValueError:
            pass

    result=set()
    for i in candidates:
        is_length=include_length and keys[i]=='length'
        raw=keys[i] in raw_byte_names
        word_field=tokens[i].start in ordinary_word_fields
        byte_index=var_integer_byte_fields.get(tokens[i].start)
        char_field=tokens[i].start in char_fields
        inline_field=tokens[i].start in inline_byte_fields
        # A structured WITH can shadow roots only inside its own span.
        # Unbounded WITH statements were rejected before collecting bindings.
        if any(start < i < end for start,end in with_spans):
            continue
        root=i-2
        if is_length or raw or char_field:
            first=i
            while first>=2 and keys[first-1]=='.' and tokens[first-2].kind=='id':first-=2
            if first>=3 and keys[first-2:first]==['^','.']:
                if char_field:continue
                root=first-3
                if tokens[root].kind!='id' or (root and keys[root-1] in ('.','^')):continue
                resolved=pointer_record(root)
                if resolved is None or keys[i+1:i+2]==['(']:continue
                record,owner,_=resolved
                if verified_member(record,owner,keys[first:i+1:2],raw):result.add(tokens[i].start)
                continue
            root=first
        name=keys[root]
        if tokens[root].kind!='id' or (root and keys[root-1] in ('.','^')):continue
        declared=bindings.get(name,[])
        if char_field:
            if not imports_known or char_shadowed:continue
            visible = [(owner, exported) for owner, available, exported in char_exports if root>=available]
            if any(char_names.intersection(exported) for _,exported in visible):continue
            char_sources = {owner.name:owner for owner,exported in visible if name in exported}
            if not declared and len(char_sources)==1 and not any(keys[n]==name for n in names):
                owner, = char_sources.values()
                if public_record_field(owner,name,keys[root+2:i+1:2],'char',project,fixed_dtcm=False):
                    result.add(tokens[i].start)
                continue
        if not declared or any(kind is None for _,kind in declared):continue
        if {n for n,_ in declared}!={n for n in names if keys[n]==name}:continue
        kinds={kind for _,kind in declared}
        # A local scalar in a separate routine need not hide a module record.
        # Only reconsider direct byte fields after resolving this exact use.
        if len(kinds)>1:
            if (not (raw or word_field or char_field or inline_field or byte_index is not None)
                    and re.fullmatch(r'b\d+',keys[i]) and i==root+2
                    and ordinary_record_byte_field(module,root,keys[i])):
                result.add(tokens[i].start)
            continue
        if root<min(n for n,_ in declared):continue
        resolved=resolve(next(iter(kinds)))
        if not resolved:continue
        record,owner,available=resolved
        if root<available:continue
        if inline_field:
            from .ascii import builtin_byte

            if (inline_scopes is None or record['packed']
                    or 'case' in owner.keys[record['start']+1:record['end']]
                    or not builtin_byte(owner,project)):
                continue
            try:
                binding = inline_scopes.resolve(root)
            except ValueError:
                continue
            if (binding.kind not in kinds or binding.declaration<available
                    or binding.storage not in ('local','module','var-parameter')
                    or has_storage_modifier(module,binding.declaration)):
                continue
            bounds = inline_byte_array_bounds(record['fields'].get(keys[i]))
            index = inline_byte_fields[tokens[i].start]
            if bounds and (index is None or bounds[0]<=index<=bounds[1]):
                result.add(tokens[i].start)
            continue
        if char_field:
            if char_sources or any(keys[n-1] in ('function','procedure','operator') for n,_ in declared):
                continue
            descriptor, _ = terminal_member(record,owner,keys[root+2:i+1:2])
            if descriptor!=('named','char'):continue
            if owner is not module:
                unclear = False
                for dependency, position in owner.imports:
                    if not owner.public(position):continue
                    providers = [unit for unit in project.modules if unit.is_unit and unit.name==dependency]
                    if len(providers)!=1 or char_names.intersection(public_names(providers[0])):
                        unclear = True
                        break
                if unclear:continue
            result.add(tokens[i].start)
            continue
        checked_var = False
        if byte_index is not None and var_scopes is not None:
            descriptor = record['fields'].get(keys[i])
            width = integer_widths.get(descriptor[1],0) if descriptor and descriptor[0]=='named' else 0
            owner_names = module_layout(owner)[1]
            scalar_is_local = width and not any(owner.keys[n] == descriptor[1] for n in owner_names)
            if scalar_is_local and owner is not module:
                for dependency, position in owner.imports:
                    if position >= record['nameIndex']:
                        continue
                    providers = [unit for unit in project.modules if unit.is_unit and unit.name == dependency]
                    if len(providers) != 1 or descriptor[1] in public_names(providers[0]):
                        scalar_is_local = False
                        break
            if (byte_index < width and scalar_is_local and not record['packed']
                    and 'case' not in owner.keys[record['start']+1:record['end']]):
                try:
                    binding = var_scopes.resolve(root)
                    checked_var = binding.storage=='var-parameter' and binding.declaration>=available
                except ValueError:
                    pass
        if word_field and not checked_var:
            if (owner is not module or i != root+2 or record['packed']
                    or 'case' in keys[record['start']+1:record['end']]
                    or record['fields'].get(keys[i]) != ('named','word')
                    or word_shadowed
                    or any(n not in word_storage for n,_ in declared)):
                continue
        elif byte_index is not None and not checked_var:
            continue
        elif i==root+2 and not raw:
            if keys[i] not in record['fields']:continue
        elif keys[i+1:i+2]==['('] or not verified_member(record,owner,keys[root+2:i+1:2],raw):continue
        # Enum identifiers lack ':'; conservatively reject possible shadowing.
        ambiguous=False
        for j in range(len(keys)-1):
            if keys[j:j+2]==['=','(']:
                end=next((k for k in range(j+2,len(keys)) if keys[k]==')'),len(keys))
                if name in keys[j+2:end]:ambiguous=True;break
        if not ambiguous:result.add(tokens[i].start)
    return result


def length_field_tokens(tokens,path,project=None):
    """Exempt verified record fields from the legacy string LENGTH intrinsic.

    Declarations are taken from complete named record layouts. Dereferences
    need one lexically bound variable of an explicitly named pointer type.
    """
    if not any(t.kind=='id' and t.text.lower()=='length' for t in tokens):return set()
    from .records import field_spans
    result=allowed_members(tokens,path,project,include_length=True)
    module=Module(tokens,path)
    for definition in definitions(module):
        if definition['fields'] is None or 'length' not in definition['fields']:continue
        for names,first,end in field_spans(tokens,definition['start'],definition['end']):
            result.update(tokens[i].start for i in names if module.keys[i]=='length')
    return result
