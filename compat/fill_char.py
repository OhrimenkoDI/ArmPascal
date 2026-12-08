"""The zero character argument of the legacy, pointer-based FillChar."""
from .ascii import ordinal, replacement
from .callback_project import Module
from .const_pointers import enum_declarations
from .sbit_bindings import public_names
from .sbit_calls import argument_spans
from .scoped_aliases import declared_names
from .with_scopes import structured_with_end


NAME = 'fillchar'
PRIMITIVES = {'byte', 'dword'}
SIGNATURE = ('(', None, ':', '^', 'byte', ';', None, ':', 'dword',
             ';', None, ':', 'byte', ')', ';')


def exact_header(module, index):
    tokens, keys = module.tokens, module.keys
    end = index+1+len(SIGNATURE)
    return (keys[index-1] == 'procedure' and end <= len(keys)
            and all(tokens[i].kind == 'id' if part is None else keys[i] == part
                    for i, part in enumerate(SIGNATURE, index+1))
            and keys[end:end+1] not in (['overload'], ['external'], ['forward']))


def has_public_signature(module, indices):
    return (len(indices) == 1 and exact_header(module, next(iter(indices)))
            and not PRIMITIVES & public_names(module))


def destination_cast(module, names, candidates):
    """Keep the original address when the call fills an entire named record."""
    if not candidates:
        return []
    from .record_members import definitions, named_pointer_scopes

    records = definitions(module)
    fields = {i for record in records for i in range(record['start'], record['end']+1)}
    scopes, aliases = named_pointer_scopes(module, names-fields)
    edits = []
    for index in candidates:
        if not aliases:
            break
        try:
            binding = scopes.resolve(index)
        except ValueError:
            continue
        alias = aliases.get(binding.kind)
        if alias is None or alias[0] >= binding.declaration:
            continue
        declaration, kind = alias
        record_names = {i for i in names-fields if module.keys[i] == kind}
        record_ids = {row['nameIndex'] for row in records if row['name'] == kind
                      and row['moduleScope'] and row['end'] < declaration}
        if len(record_ids) == 1 and record_ids == record_names:
            token = module.tokens[index]
            edits.append((token.start, token.end, f'System.PByte({token.text})'))
    return edits


def lower_fill_char(tokens, path, project):
    keys = [token.text.lower() for token in tokens]
    calls = []
    for i, key in enumerate(keys[1:-1], 1):
        if key != NAME or keys[i+1] != '(' or keys[i-1] not in ('begin', ';', 'then', 'else', 'do', ':'):
            continue
        args = argument_spans(keys, i+1)
        if len(args) == 3:
            first, end = args[2]
            if keys[first] == '#' and ordinal(tokens, first) == (0, end):
                calls.append((i, first, end, args[:2]))
    if not calls:
        return [], set()

    module = Module(tokens, path)
    if any(key in ('object', 'class', 'operator', 'overload') for key in keys):
        return [], set()
    names = declared_names(module) | enum_declarations(module)
    locals_ = sorted(i for i in names if keys[i] == NAME)
    if PRIMITIVES & {keys[i] for i in names}:
        return [], set()
    available = None
    if locals_:
        if (len(locals_) != 2 or not module.public(locals_[0]) or module.public(locals_[1])
                or not all(exact_header(module, i) for i in locals_)):
            return [], set()
        available = locals_[1]+len(SIGNATURE)+1

    units = {}
    for owner in getattr(project, 'modules', ()):
        if owner.is_unit:
            units.setdefault(owner.name, []).append(owner)
    imported = {}
    for dependency, position in module.imports:
        owners = units.get(dependency, ())
        if len(owners) != 1:
            return [], set()
        owner = owners[0]
        exports = public_names(owner)
        if PRIMITIVES & exports:
            return [], set()
        if NAME not in exports:
            continue
        public = {i for i in owner.declarations if owner.public(i) and owner.keys[i] == NAME}
        if not has_public_signature(owner, public):
            return [], set()
        for used, context in owner.imports:
            if owner.public(context):
                matches = units.get(used, ())
                if len(matches) != 1 or PRIMITIVES & public_names(matches[0]):
                    return [], set()
        start = module.boundary if module.is_unit and not module.public(position) else 0
        imported[dependency] = min(start, imported.get(dependency, start))
    if len(imported)+(available is not None) != 1:
        return [], set()
    if available is None:
        available = next(iter(imported.values()))

    with_scopes = [(i, structured_with_end(tokens, keys, i))
                   for i, key in enumerate(keys) if key == 'with']
    if any(end is None for _, end in with_scopes):
        return [], set()
    edits, handled, destination_candidates = [], set(), []
    for i, first, end, (destination, count) in calls:
        if i >= available and not any(start <= i <= stop for start, stop in with_scopes):
            edits.extend(replacement(tokens, first, 0, end))
            handled.add(tokens[first].start)
            p, p_end = destination
            n, n_end = count
            if (p_end == p+1 and tokens[p].kind == 'id'
                    and keys[n:n_end] == ['sizeof', '(', keys[p], '^', ')']):
                destination_candidates.append(p)
    edits.extend(destination_cast(module, names, destination_candidates))
    return edits, handled
