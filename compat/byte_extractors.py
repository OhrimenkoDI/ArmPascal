"""Lower writable byte selectors on scalar storage and verified Word fields."""

INDEX = {'lo': 0, 'hi': 1, 'higher': 2, 'highest': 3}


DIRECT_WORD_TARGETS = {'STM32F401CC', 'STM32F401RC', 'STM32F401RE'}
WORD_TYPES = {'integer', 'word'}
STORAGE_DIRECTIVES = {'absolute', 'volatile', 'sfr', 'far', 'external'}


def direct_word_destinations(tokens, path, assignments, target, project):
    candidates = [start for start, close in assignments
                  if close == start + 3 and tokens[start].text.lower() in ('lo', 'hi')
                  and tokens[start + 2].kind == 'id']
    if target not in DIRECT_WORD_TARGETS or not candidates:
        return set()
    from .callback_project import Module
    from .ram_scopes import ScalarScopes
    from .scoped_aliases import declared_names
    from .sbit_bindings import public_names

    module = Module(tokens, path)
    names = {module.keys[index] for index in declared_names(module)}
    protected = WORD_TYPES | {'system'}
    if names & protected or {'with', 'object', 'class', 'label'}.intersection(module.keys):
        return set()
    for dependency, _ in module.imports:
        sources = [unit for unit in getattr(project, 'modules', ())
                   if unit.is_unit and unit.name == dependency]
        if len(sources) != 1 or public_names(sources[0]) & protected:
            return set()

    def unsupported(_index, _message):
        raise ValueError

    try:
        scopes = ScalarScopes(module, {kind: kind for kind in WORD_TYPES}, unsupported)
    except ValueError:
        return set()

    verified = set()
    for start in candidates:
        try:
            binding = scopes.resolve(start + 2)
        except ValueError:
            continue
        colon = binding.declaration + 1
        while module.keys[colon:colon + 1] == [',']:
            colon += 2
        directive = module.keys[colon + 3:colon + 4]
        if directive and directive[0] in STORAGE_DIRECTIVES:
            continue
        verified.add(start)
    return verified


def indexed_case_labels(module, fields):
    """Prove the index of consecutive, side-effect-free stores in a CASE arm."""
    from .ram_scopes import ScalarScopes
    from .record_members import has_storage_modifier

    if not fields:
        return {}

    def unsupported(_index, reason):
        raise ValueError(reason)

    try:
        scopes = ScalarScopes(module, {'byte':'byte'}, unsupported)
    except ValueError:
        return {}
    keys = module.keys
    result = {}
    for start, key in enumerate(keys[:-5]):
        if key != 'case' or keys[start+2] != 'of':
            continue
        index = keys[start+1]
        try:
            binding = scopes.resolve(start+1)
        except ValueError:
            continue
        if binding.storage not in ('module','local') or has_storage_modifier(module,binding.declaration):
            continue
        first = start+3
        labels = []
        while first < len(keys) and module.tokens[first].kind == 'number' and len(labels) < 16:
            literal = keys[first]
            if not literal.isascii() or not literal.isdecimal() or len(literal) > 3 or int(literal) > 255:
                break
            labels.append(int(literal))
            first += 1
            if keys[first:first+1] != [',']:
                break
            first += 1
        if not labels or keys[first:first+2] != [':','begin']:
            continue
        first += 2
        while first in fields and keys[first+6] == index:
            rhs = first+12
            if (rhs+4>=len(keys) or module.tokens[rhs].kind!='id' or keys[rhs+1]!='['
                    or module.tokens[rhs+2].kind not in ('number','hex') or keys[rhs+3:rhs+5]!=[']',';']):
                break
            result[first] = tuple(labels)
            first = rhs+5
    return result


def dtcm_real_destinations(tokens, path, fields, indexed_fields, target, project, dtcm_record=None):
    from .absolute_ram import TARGET
    if target!=TARGET or not (fields or indexed_fields) or project is None:
        return {}

    from .callback_project import Module
    from .const_pointers import enum_declarations
    from .record_members import public_plain_record, public_record_field
    from .sbit_bindings import public_names
    from .scoped_aliases import declared_names
    from .with_scopes import structured_with_end

    module = Module(tokens,path)
    keys = module.keys
    reserved = {'real','system'}
    declared = {keys[i] for i in declared_names(module) | enum_declarations(module)}
    if declared & reserved or {'class','object','label'}.intersection(keys):
        return {}
    with_spans = [(i,structured_with_end(tokens,keys,i)) for i,key in enumerate(keys) if key=='with']
    if any(end is None for _,end in with_spans):
        return {}
    owners = {}
    for name,i in module.imports:
        matches = [owner for owner in project.modules if owner.is_unit and owner.name==name]
        if len(matches)!=1:
            return {}
        owner, = matches
        names = public_names(owner)
        if names & reserved:
            return {}
        available = module.boundary if module.is_unit and not module.public(i) else 0
        owners[name] = owner,names,min(available,owners.get(name,(None,None,available))[2])

    from .aero15t_dtcm import PROFILE
    bounded = indexed_case_labels(module,indexed_fields) if dtcm_record and dtcm_record[1]==PROFILE else {}
    if 'byte' in declared or any('byte' in names for _,names,_ in owners.values()):
        bounded = {}
    verified, layouts = {}, {}
    for start in set(fields) | bounded.keys():
        name, field = keys[start+2], keys[start+4]
        if name in declared or any(first<=start<=end for first,end in with_spans):
            continue
        visible = [owner for owner,names,available in owners.values() if available<=start and name in names]
        if len(visible)!=1:
            continue
        owner, = visible
        if owner.name in declared or module.name==owner.name:
            continue
        if any(other is not owner and owner.name in names for other,names,available in owners.values()
               if available<=start):
            continue
        dtcm_layout = dtcm_record[1] if dtcm_record and owner.path==dtcm_record[0] else None
        if start in bounded:
            if dtcm_layout != PROFILE:
                continue
            members = (tokens[start+4].text,tokens[start+9].text)
            indices = bounded[start]
            paths = [public_record_field(owner,name,members,'real',project,fixed_dtcm=True,
                                         dtcm_layout=dtcm_layout,indexed_member=(0,index))
                     for index in indices]
            if all(paths):
                verified[start] = paths[0].replace(f'[{indices[0]}]', f'[{tokens[start+6].text}]', 1)
            continue
        identity = owner.name,name
        if identity not in layouts:
            layouts[identity] = public_plain_record(owner,name,'real',project,fixed_dtcm=True,dtcm_layout=dtcm_layout)
        layout = layouts[identity]
        if layout is None:
            continue
        index, record = layout
        if record['fields'].get(field)==('named','real') and 'case' not in owner.keys[record['start']:record['end']]:
            verified[start] = f'{owner.tokens[1].text}.{owner.tokens[index].text}.{tokens[start+4].text}'
    return verified


def lower_byte_destinations(tokens, path, *, target=None, project=None, dtcm_record=None):
    from .frontend import CompatibilityError

    keys = [token.text.lower() for token in tokens]
    assignments, fields, indexed_fields = [], {}, {}
    for i, key in enumerate(keys):
        if key not in INDEX or keys[i+1:i+2] != ['(']:
            continue
        depth, close = 1, i+2
        while close < len(keys) and depth:
            if keys[close] == '(':
                depth += 1
            elif keys[close] == ')':
                depth -= 1
            if depth:
                close += 1
        if keys[close+1:close+2] != [':=']:
            continue
        assignments.append((i,close))
        if (close == i+5 and keys[i+3] == '.' and tokens[i+2].kind == tokens[i+4].kind == 'id'):
            fields[i] = tokens[i+4].start
        elif (close==i+10 and keys[i+3]=='.' and keys[i+5]=='[' and keys[i+7:i+9]==[']','.']
              and all(tokens[i+offset].kind=='id' for offset in (2,4,6,9))):
            indexed_fields[i] = tokens[i+9].start

    word_fields = {i:offset for i,offset in fields.items() if keys[i] in ('lo','hi')}
    real_fields = dtcm_real_destinations(tokens,path,fields,indexed_fields,target,project,dtcm_record)
    verified_fields = set()
    from .absolute_ram import TARGET as F767_TARGET
    var_fields = {offset:INDEX[keys[i]] for i,offset in fields.items()} if target==F767_TARGET else {}
    if word_fields or var_fields:
        from .record_members import allowed_members
        verified_fields = allowed_members(tokens, path, project, ordinary_word_fields=word_fields.values(),
                                          var_integer_byte_fields=var_fields)
    direct_words = direct_word_destinations(tokens, path, assignments, target, project) if assignments else set()
    edits, destinations = [], set()
    for i,close in assignments:
        direct = close == i+3 and tokens[i+2].kind == 'id'
        if ((not direct and i not in real_fields and fields.get(i) not in verified_fields) or
                (i and keys[i-1] in ('.', '@', '^'))):
            raise CompatibilityError(path, tokens[i], 'MP040',
                                     'Writable byte selectors require named integer storage, a verified record field or a verified F767 DTCM Real field')
        if i in direct_words or i in real_fields:
            name = real_fields[i] if i in real_fields else tokens[i+2].text
            edits.append((tokens[i].start, tokens[close].end, f'System.PByte(@{name})[{INDEX[keys[i]]}]'))
        else:
            edits.append((tokens[i].start, tokens[i].end, 'MikroByteSlot'))
            edits.append((tokens[close].start, tokens[close].end, f', {INDEX[keys[i]]})^'))
        destinations.add(tokens[i].start)
    return edits, destinations
