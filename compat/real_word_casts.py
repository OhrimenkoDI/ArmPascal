"""Resolve explicit Byte and Word casts of proven binary32 expressions."""

from .callback_project import Module
from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .record_members import ordinary_record_members, public_record_field
from .records import parameter_regions
from .sbit_bindings import public_names
from .sbit_calls import argument_spans
from .scoped_aliases import declared_names


BUILTINS = {'word', 'real', 'single', 'mikrocompat', 'system'}
FLOAT_TYPES = {'real': 'single', 'single': 'single'}
REAL_OPERATORS = frozenset({'+', '-', '*', '/', '(', ')'})


def lower_real_word_casts(tokens, path, project, existing_edits):
    keys = [token.text.casefold() for token in tokens]
    calls = [i for i in range(1, len(tokens) - 2)
             if keys[i] in ('byte', 'word') and keys[i+1] == '(' and keys[i-1] != '.']
    if not calls:
        return []
    module = Module(tokens, path)
    declarations = {keys[i] for i in declared_names(module) | enum_declarations(module)}
    if (module.name in BUILTINS or BUILTINS & declarations
            or {'with', 'object', 'class'}.intersection(keys)):
        return []
    imports = []
    byte_shadowed = 'byte' in declarations or module.name == 'byte'
    for dependency, position in module.imports:
        owners = [owner for owner in getattr(project, 'modules', ()) if owner.is_unit and owner.name == dependency]
        if len(owners) != 1:
            return []
        owner, = owners
        names = public_names(owner)
        if BUILTINS.intersection(names):
            return []
        byte_shadowed |= 'byte' in names
        visible = module.boundary if module.is_unit and not module.public(position) else 0
        imports.append((owner, visible, names))

    def unresolved(_index, reason):
        raise ValueError(reason)

    try:
        scopes = ScalarScopes(module, FLOAT_TYPES, unresolved)
    except ValueError:
        return []

    def bindings(root):
        scope = scopes.owners[root]
        candidates = scopes.names.get(keys[root], ())
        local = [binding for binding in candidates if scope and binding.scope == scope]
        return local or [binding for binding in candidates if not binding.scope]

    def real_field(root, members):
        name = keys[root]
        if bindings(root):
            return ordinary_record_members(module, root, members, 'real', local_storage=True) in (
                ('named', 'real'), ('named', 'single'))
        owners = [owner for owner, start, names in imports if start <= root and name in names]
        if len(owners) != 1:
            return False
        return any(public_record_field(owners[0], name, members, kind, project, fixed_dtcm=False)
                   for kind in FLOAT_TYPES)

    regions = {start: end for start, end, _ in parameter_regions(tokens)}

    def real_result(declaration):
        if keys[declaration - 1] != 'function':
            return False
        after = declaration + 1
        if keys[after:after+2] == ['(', ')']:
            after += 2
        elif keys[after:after+1] == ['(']:
            start = after + 1
            while start in regions:
                end = regions[start]
                if keys[end] == ')':
                    after = end + 1
                    break
                start = end + 1
        return (keys[after:after+1] == [':'] and keys[after+2:after+3] == [';']
                and keys[after+1] in FLOAT_TYPES)

    def is_real_function(root):
        visible = bindings(root)
        return bool(visible) and sum(binding.declaration in scopes.bodies for binding in visible) == 1 and all(
            binding.declaration < root and not binding.scope and real_result(binding.declaration)
            for binding in visible
        )

    def is_real_constant(root):
        visible = bindings(root)
        if len(visible) != 1:
            return False
        declaration = visible[0].declaration
        if declaration >= root or keys[declaration+1:declaration+2] != ['=']:
            return False
        value = declaration + 2
        if keys[value] in ('+', '-'):
            value += 1
        return tokens[value].kind == 'real_number' and keys[value+1:value+2] == [';']

    edits = []
    for call in calls:
        is_byte = keys[call] == 'byte'
        if is_byte and byte_shadowed:
            continue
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
                elif i + 1 < end and keys[i + 1] == '(':
                    if not is_real_function(root):
                        break
                    if keys[i+2:i+3] == [')']:
                        i += 2
                    else:
                        arguments = argument_spans(keys, i + 1)
                        if not arguments or arguments[-1][1] >= end:
                            break
                        i = arguments[-1][1]
                elif is_real_constant(root):
                    literals.append(i)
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
            conversion = 'MikroCompat.MikroSingleToWord'
            if is_byte:
                conversion = 'System.Byte(' + conversion
                edits.append((tokens[end].end, tokens[end].end, ')'))
            edits.append((tokens[call].start, tokens[call].end, conversion))
            for i in literals:
                value = tokens[i]
                edits.append((value.start, value.end, f'System.Single({value.text})'))
    return edits
