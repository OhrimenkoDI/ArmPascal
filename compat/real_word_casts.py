"""Resolve explicit Word casts of proven binary32 expressions."""

from .callback_project import Module
from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .record_members import ordinary_record_members, public_record_field
from .sbit_bindings import public_names
from .sbit_calls import argument_spans
from .scoped_aliases import declared_names


BUILTINS = {'word', 'real', 'single', 'mikrocompat', 'system'}
FLOAT_TYPES = {'real': 'single', 'single': 'single'}
REAL_OPERATORS = frozenset({'+', '-', '*', '/', '(', ')'})


def lower_real_word_casts(tokens, path, project, existing_edits):
    keys = [token.text.casefold() for token in tokens]
    calls = [i for i in range(1, len(tokens) - 2)
             if keys[i:i+2] == ['word', '('] and keys[i-1] != '.']
    if not calls:
        return []
    module = Module(tokens, path)
    if (module.name in BUILTINS or any(keys[i] in BUILTINS for i in declared_names(module) | enum_declarations(module))
            or {'with', 'object', 'class'}.intersection(keys)):
        return []
    imports = []
    for dependency, position in module.imports:
        owners = [owner for owner in getattr(project, 'modules', ()) if owner.is_unit and owner.name == dependency]
        if len(owners) != 1:
            return []
        owner, = owners
        names = public_names(owner)
        if BUILTINS.intersection(names):
            return []
        visible = module.boundary if module.is_unit and not module.public(position) else 0
        imports.append((owner, visible, names))

    def unresolved(_index, reason):
        raise ValueError(reason)

    try:
        scopes = ScalarScopes(module, FLOAT_TYPES, unresolved)
    except ValueError:
        return []

    def real_field(root, members):
        scope = scopes.owners[root]
        name = keys[root]
        declarations = scopes.names.get(name, ())
        visible = [binding for binding in declarations if binding.scope in (0, scope)]
        if visible:
            return ordinary_record_members(module, root, members, 'real', local_storage=True) in (
                ('named', 'real'), ('named', 'single'))
        owners = [owner for owner, start, names in imports if start <= root and name in names]
        if len(owners) != 1:
            return False
        return any(public_record_field(owners[0], name, members, kind, project, fixed_dtcm=False)
                   for kind in FLOAT_TYPES)

    edits = []
    for call in calls:
        spans = argument_spans(keys, call + 1)
        if len(spans) != 1:
            continue
        first, end = spans[0]
        if any(start < tokens[end].end and stop > tokens[call].start for start, stop, _ in existing_edits):
            continue
        has_real = False
        literals = []
        i = first
        while i < end:
            if tokens[i].kind == 'id':
                root = i
                members = []
                while i + 2 < end and keys[i + 1] == '.' and tokens[i + 2].kind == 'id':
                    members.append(keys[i + 2])
                    i += 2
                if members:
                    if not real_field(root, members):
                        break
                else:
                    try:
                        scopes.resolve(root)
                    except ValueError:
                        break
                has_real = True
            elif tokens[i].kind == 'real_number':
                literals.append(i)
            elif keys[i] not in REAL_OPERATORS:
                break
            i += 1
        else:
            if not has_real:
                continue
            edits.append((tokens[call].start, tokens[call].end, 'MikroCompat.MikroSingleToWord'))
            for i in literals:
                value = tokens[i]
                edits.append((value.start, value.end, f'System.Single({value.text})'))
    return edits
