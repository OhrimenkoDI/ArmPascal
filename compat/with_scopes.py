"""Bounded checks for Pascal WITH statements and named LABEL lists."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ApprovedWith:
    start: int
    end: int
    field_positions: frozenset[int]


def named_label_positions(tokens,keys,index):
    end=next((i for i in range(index+1,len(keys)) if keys[i]==';'),len(keys))
    names=range(index+1,end,2)
    if (end==len(keys) or (end-index)%2 or not names
            or any(tokens[i].kind!='id' for i in names)
            or any(keys[i]!=',' for i in range(index+2,end,2))):
        return None
    return names


def declared_named_labels(tokens, keys):
    labels = set()
    for i, key in enumerate(keys):
        if key=='label':
            positions=named_label_positions(tokens,keys,i)
            if positions is None:
                return None
            labels.update(keys[position] for position in positions)
    for i, key in enumerate(keys):
        if key=='goto' and (i+1>=len(keys) or keys[i+1] not in labels):
            return None
    return labels


def approved_with_at(approved, index):
    if approved is None:
        return None
    if isinstance(approved, ApprovedWith):
        return approved if approved.start == index else None
    return approved.get(index)


def structured_with_end(tokens, keys, index, approved=None):
    """Find the lexical end of a direct or separately verified WITH statement."""
    scope = approved_with_at(approved,index)
    if scope is not None:
        return scope.end
    if keys[index+2:index+4]!=['do','begin'] or tokens[index+1].kind!='id':
        return None
    depth = 1
    for i in range(index+4,len(keys)):
        key = keys[i]
        if key in ('begin','case','try'):
            depth += 1
        elif key=='end':
            depth -= 1
            if depth==0:
                return i if keys[i+1:i+2] in ([';'],['else'],['end'],['until'],['.']) else None
        elif key in ('asm','record','procedure','function','operator','implementation','initialization','finalization'):
            return None
    return None


def _check_shadow_arguments(scopes, bindings, owner, args):
    """Check all actuals when a formal can be hidden by a WITH field."""
    from .frontend import CompatibilityError
    from .record_constants import RANGES

    module = scopes.module
    keys = module.keys
    begin, _ = scopes.bodies[owner]
    formals = [bindings[p] for p in range(owner+1, begin)
               if p in bindings and bindings[p].storage == 'value-parameter']
    for (first, stop), formal in zip(args, formals, strict=True):
        token = module.tokens[first]
        kind = formal.kind
        if stop == first+1:
            if token.kind in ('number', 'hex'):
                # Never rely on FPC silently truncating out-of-range arguments.
                if token.kind == 'hex':
                    digits = token.text[1:] if token.text.startswith('$') else token.text[2:]
                    radix = 16
                else:
                    digits, radix = token.text, 10
                if (digits.isascii() and len(digits) <= 10
                        and (radix == 16 or digits.isdecimal())
                        and int(digits, radix) <= RANGES[kind][1]):
                    continue
            elif token.kind == 'id':
                try:
                    actual = scopes.resolve(first)
                except ValueError:
                    actual = None
                if actual is not None and actual.storage == 'module' and actual.kind == kind:
                    pos = actual.declaration
                    if (pos in bindings and keys[pos-1] in ('var',';')
                            and keys[pos+1:pos+4] == [':',kind,';']):
                        continue
        raise CompatibilityError(module.path, token, 'MP021',
            f'Pointer WITH argument for {module.tokens[formal.declaration].text} '
            f'requires an in-range {kind} literal or a direct {kind} variable')


def _direct_calls(scopes, shared, bindings, verified, shadow_owner):
    """Check arity in main and exclude unverified calls between procedures."""
    from .sbit_calls import argument_spans

    keys = scopes.module.keys
    counts = {routine: 0 for routine in shared}
    for binding in bindings.values():
        if binding.scope in shared and binding.storage == 'value-parameter':
            counts[binding.scope] += 1
    routines = {keys[r]: r for r in shared}
    for pos, name in enumerate(keys):
        routine = routines.get(name)
        if routine is None or pos == routine or pos in verified:
            continue
        if scopes.owners[pos]:
            return False
        if not counts[routine]:
            # A local variable can share a parameter's name even when
            # its own procedure has no arguments. Reject malformed lists.
            after = pos + (3 if keys[pos+1:pos+3] == ['(', ')'] else 1)
        else:
            args = argument_spans(keys, pos+1) if keys[pos+1:pos+2] == ['('] else ()
            if len(args) != counts[routine]:
                return False
            if routine == shadow_owner:
                if keys[pos-1] not in ('begin',';','then','else','do','repeat',':'):
                    return False
                _check_shadow_arguments(scopes, bindings, routine, args)
            after = args[-1][1] + 1
        if after >= len(keys) or keys[after] not in (';', 'end', 'else', 'until'):
            return False
    return True


def _routine_bindings(scopes, declared, unsigned):
    """Index unambiguous declarations by position, never by spelling alone."""
    by_position = {}
    reused = {}
    shared_parameters = set()
    for name, bindings in scopes.names.items():
        # ScalarScopes excludes record fields and enumerators. They must
        # still count as conflicts, as must the program name.
        if (name == scopes.module.name or
                {b.declaration for b in bindings} != set(declared.get(name, ()))):
            continue
        if len(bindings) > 1:
            owners = {b.scope for b in bindings}
            # Each independent routine must have exactly one binding.
            # The declaration walk checks its storage at its own position.
            if (len(owners) != len(bindings) or not owners.issubset(scopes.bodies)
                    or any(b.storage not in ('local', 'value-parameter') or b.kind not in unsigned
                           for b in bindings)):
                continue
            if any(b.storage == 'value-parameter' for b in bindings):
                shared_parameters.update(owners)
            reused[name] = owners
        for binding in bindings:
            by_position[binding.declaration] = binding

    # A third routine or the main block cannot borrow a repeated name.
    if reused:
        for i, name in enumerate(scopes.module.keys):
            if name in reused and scopes.owners[i] not in reused[name]:
                return None
    return by_position, shared_parameters


def _scalar_copy_call(scopes, bindings, owner, callee, pos):
    """Prove a direct call that only copies value parameters to scalar globals."""
    from .sbit_calls import argument_spans

    keys = scopes.module.keys
    begin, end = scopes.bodies[callee]
    if (callee >= owner or 'var' in keys[callee:begin] or keys[pos-1] not in ('begin', ';')
            or keys[pos+1:pos+2] != ['(']):
        return False
    formals = [bindings[i] for i in range(callee+1, begin)
               if i in bindings and bindings[i].storage == 'value-parameter']
    args = argument_spans(keys, pos+1)
    if not formals or len(args) != len(formals) or keys[args[-1][1]+1:args[-1][1]+2] != [';']:
        return False
    # Neither fields, expressions nor addresses can be forwarded. Resolve
    # each argument in the caller and each assignment in the callee.
    for (first, stop), formal in zip(args, formals):
        if stop != first+1:
            return False
        actual = scopes.resolve(first)
        if (actual.scope != owner or actual.storage != 'value-parameter'
                or actual.kind != formal.kind or actual.declaration not in bindings):
            return False
    if end-begin-1 != 4*len(formals):
        return False
    sources, targets = set(), set()
    for i in range(begin+1, end, 4):
        if keys[i+1] != ':=' or keys[i+3] != ';':
            return False
        dest, src = scopes.resolve(i), scopes.resolve(i+2)
        d = dest.declaration
        if (dest.storage != 'module' or d not in bindings or keys[d-1] not in ('var',';')
                or keys[d+1:d+4] != [':', dest.kind, ';'] or src.kind != dest.kind
                or src.scope != callee or src.storage != 'value-parameter'
                or d in targets or src.declaration in sources):
            return False
        targets.add(d)
        sources.add(src.declaration)
    return True


def _unsigned_aliases(keys, unsigned, unique):
    """Single-hop type aliases in the program header, never CONST or local names."""
    aliases = set()
    section = None
    depth = 0
    for pos, name in enumerate(keys):
        if name in ('procedure', 'begin'):
            break
        if name == 'record':
            depth += 1
        elif name == 'end':
            depth -= 1
        if depth:
            continue
        if name in ('type', 'var', 'const'):
            section = name
        elif (section == 'type' and keys[pos-1] in ('type', ';')
              and pos + 3 < len(keys) and keys[pos+1] == '=' and keys[pos+2] in unsigned
              and keys[pos+3:pos+4] == [';'] and unique(name) == pos):
            aliases.add(name)
    return aliases


def _local_pointer_scope(module, index, pointer, obj, unsigned, unique, declared, record):
    """Both bindings must be private locals of one top-level procedure."""
    from .ram_scopes import ScalarScopes

    def reject(_position, _reason):
        raise ValueError

    keys = module.keys
    try:
        scopes = ScalarScopes(module, {kind:kind for kind in unsigned}, reject)
    except ValueError:
        return None
    owner = scopes.owners[index]
    if owner not in scopes.bodies or keys.count('procedure') != len(scopes.bodies):
        return None
    begin, end = scopes.bodies[owner]
    if not begin < index-5 < index < end:
        return None

    # Match exactly one value parameter or standalone local to one field.
    # Resolve declarations for the two scopes independently. The entire
    # formal list and local VAR section are validated below.
    aliases = _unsigned_aliases(keys, unsigned, unique)
    routine_names = declared.copy()
    hidden = set()
    hidden_formal = False
    for name in record['fields']:
        sites = declared.get(name, ())
        candidates = scopes.names.get(name, ())
        if len(sites) != 2 or len(candidates) != 1 or name == module.name:
            continue
        local, = candidates
        pos = local.declaration
        if (local.scope != owner or pos not in sites
                or not any(record['start'] < s < record['end'] for s in sites)):
            continue
        if local.storage == 'value-parameter' and local.kind in unsigned:
            hidden_formal = True
        elif (local.storage != 'local' or keys[pos-1] not in ('var',';')
              or keys[pos+1] != ':' or keys[pos+3:pos+4] != [';']):
            continue
        routine_names[name] = [pos]
        hidden.add(pos)
    if hidden:
        local_names = {keys[pos] for pos in hidden}
        for pos, name in enumerate(keys):
            # Neither main nor an unrelated procedure may borrow the local.
            # Qualified fields on another object are resolved separately.
            if (name in local_names and scopes.owners[pos] != owner
                    and pos not in declared[name] and keys[pos-1] != '.'):
                return None
    indexed = _routine_bindings(scopes, routine_names, unsigned)
    if indexed is None:
        return None
    bindings, checked_routines = indexed
    if hidden_formal:
        # Even a single procedure must receive every value it shadows.
        checked_routines.add(owner)

    # Only the owner may have a private record/pointer pair and call
    # earlier scalar copy procedures. Its WITH body is checked separately.
    calls = {}
    routines = {keys[r]: r for r in scopes.bodies}
    for routine, (first, last) in scopes.bodies.items():
        if unique(keys[routine]) != routine:
            return None
        pair = (pointer, obj) if routine == owner else ()
        if not _checked_with_declarations(scopes, routine, unsigned, bindings, pair, aliases):
            return None
        if len(routines) > 1:
            for pos in range(first+1,last):
                name = keys[pos]
                if name in routines and routines[name] != routine:
                    if routine != owner:
                        return None
                    calls[pos] = routines[name]
                if routine != owner and name == keys[obj]:
                    return None
    if calls:
        try:
            for pos, callee in calls.items():
                if not _scalar_copy_call(scopes, bindings, owner, callee, pos):
                    return None
        except ValueError:
            return None
        checked_routines.update({owner, *calls.values()})
    # Validate main-block arity after proving individual cross-routine
    # calls. A formal can share a name with an independent binding in the
    # caller. Exempt only the exact positions verified above.
    shadow_owner = owner if hidden_formal else None
    if checked_routines and not _direct_calls(scopes, checked_routines, bindings, calls, shadow_owner):
        return None
    return end, hidden


def _checked_with_declarations(scopes, routine, unsigned, bindings, pair, aliases):
    """Check one procedure's own value parameters and local storage."""
    keys = scopes.module.keys
    begin, _ = scopes.bodies[routine]

    def binding_at(pos, storage):
        binding = bindings.get(pos)
        if binding is None or binding.scope != routine or binding.storage != storage:
            return None
        return binding

    # Validate each name in A,B:Word against the same formal section.
    # A value parameter must never be inferred from a VAR/CONST/OUT group.
    cursor = routine + 1
    if keys[cursor] == '(':
        cursor += 1
        while cursor + 3 < begin:
            formal = binding_at(cursor, 'value-parameter')
            if (formal is None or formal.kind not in unsigned
                    or keys[cursor] in ('var', 'const', 'out', 'constref')):
                return False
            if keys[cursor+1] == ',':
                cursor += 2
                continue
            if keys[cursor+1:cursor+3] != [':', formal.kind]:
                return False
            cursor += 4
            if keys[cursor-1] == ')':
                break
            if keys[cursor-1] != ';':
                return False
        else:
            return False
    if keys[cursor] != ';':
        return False
    if cursor+1 == begin:
        return not pair
    if keys[cursor+1] != 'var':
        return False
    cursor += 2

    # Consume the entire VAR section. Besides the proven pair, accept only
    # direct unsigned locals (including groups) or a standalone alias.
    required = set(pair)
    while cursor < begin:
        local = binding_at(cursor, 'local')
        if local is None:
            return False
        if cursor in required:
            required.remove(cursor)
            cursor += 5 if keys[cursor+2] == '^' else 4
        elif (keys[cursor-1] in ('var', ';') and keys[cursor+1] == ':'
              and keys[cursor+2] in aliases and keys[cursor+3:cursor+4] == [';']):
            cursor += 4
        elif local.kind not in unsigned:
            return False
        elif keys[cursor+1] == ',':
            cursor += 2
        elif keys[cursor+1:cursor+4] == [':', local.kind, ';']:
            cursor += 4
        else:
            return False
    return cursor == begin and not required


def stable_pointer_with(tokens, keys, index, path):
    """Prove a single private pointer binding in a self-contained program."""
    from .callback_project import Module
    from .const_pointers import enum_declarations
    from .frontend import CompatibilityError
    from .records import plain_with_fields, record_definitions
    from .scoped_aliases import declared_names

    i = index
    if (i < 6 or keys[0] != 'program' or keys[i+2:i+5] != ['^','do','begin']
            or tokens[i+1].kind != 'id' or tokens[i-2].kind != 'id'):
        return None
    ptr, obj = keys[i+1], keys[i-2]
    # Require an unconditional direct assignment in the same statement list.
    if (keys[i-6] not in ('begin',';') or keys[i-5:i] != [ptr,':=','@',obj,';']
            or keys.count(ptr) != 3 or keys.count('with') != 1
            or keys.count('@') != 1 or keys.count('^') != 2):
        return None
    forbidden = {'uses','function','operator','asm','absolute','external',
                 'volatile','sfr','sbit','iv','ics','goto','label','interrupt','alias',
                 'class','object','implementation','initialization','finalization'}
    if forbidden.intersection(keys) or any(t.kind == 'directive' for t in tokens):
        return None
    module = Module(tokens, path)
    declared = {}
    for n in declared_names(module) | enum_declarations(module):
        declared.setdefault(keys[n], []).append(n)

    def unique(name):
        sites = declared.get(name, ())
        return sites[0] if len(sites) == 1 and name != module.name else None

    p, v = unique(ptr), unique(obj)
    # Earlier procedures may have their own BEGIN. The lexical owner
    # and its declaration boundary are checked by _local_pointer_scope.
    start = i-5 if 'procedure' in keys else keys.index('begin')
    for n in (p, v):
        if (n is None or n >= start or keys[n-1] not in ('var',';') or keys[n+1] != ':'
                or next((k for k in reversed(keys[:n]) if k in ('var','type','const')), None) != 'var'):
            return None
    base = keys[v+2]
    if keys[v+3:v+4] != [';']:
        return None
    if keys[p+2:p+5] != ['^',base,';']:
        alias = unique(keys[p+2])
        if (alias is None or alias >= p or keys[p+3:p+4] != [';']
                or keys[alias+1:alias+5] != ['=','^',base,';']):
            return None
    definitions = record_definitions(tokens, {})
    records = [r for r in definitions if r['name'] == base]
    if len(records) != 1:
        return None
    record, = records
    if (record['packed'] or not record['fields'] or 'case' in record['references']
            or record['end'] >= v or unique(base) != record['start']-2):
        return None
    unsigned = {'byte','word','dword'}
    if (unsigned | {'system'}).intersection(declared):
        return None
    local_owner = routine_end = None
    hidden = set()
    if 'procedure' in keys:
        local = _local_pointer_scope(module, i, p, v, unsigned, unique, declared, record)
        if local is None:
            return None
        routine_end, hidden = local
        local_owner = (i, v)
    for name, field in record['fields'].items():
        if not name:  # layout metadata
            continue
        sites = set(declared.get(name, ())) - hidden
        if (len(sites) != 1 or name == module.name
                or not record['start'] < next(iter(sites)) < record['end']
                or field[0] != 'named' or field[1] not in unsigned):
            return None

    # Validate the body as a direct WITH on the proven object. Only this
    # temporary token view changes. The compiler still receives the original Ptr^.
    view = [*tokens[:i+1], tokens[i-2], *tokens[i+3:]]
    names = [*keys[:i+1], obj, *keys[i+3:]]
    end = structured_with_end(view, names, i)
    if end is None or end == i+4 or (routine_end is not None and end+1 >= routine_end):
        return None
    permitted = record['fields'].keys() | {'if','then','else','begin','end'}
    if any(t.kind == 'id' and t.text.lower() not in permitted for t in view[i+4:end]):
        return None
    try:
        fields = plain_with_fields(view, names, path, definitions, {}, [i],
                                   local_owner=local_owner, hidden_locals=hidden)
    except CompatibilityError:
        return None
    return ApprovedWith(i, end+1, frozenset(fields))


def guard_pointer_with(tokens, path):
    from .frontend import CompatibilityError
    keys = [t.text.lower() for t in tokens]
    for i, key in enumerate(keys):
        if key != 'with':
            continue
        # A caret anywhere in the target is conservative: pointer reads inside
        # an array index also need an independently verified evaluation policy.
        for j in range(i+1, len(keys)):
            if keys[j] in ('do', ';', 'begin', 'end'):
                break
            if keys[j] == '^':
                if j == i+2 and stable_pointer_with(tokens, keys, i, path) is not None:
                    break
                raise CompatibilityError(path, tokens[j], 'MP021',
                    'Pointer WITH evaluation differs: mikroPascal follows pointer rebinding, FPC captures the initial record; use explicit field accesses')
