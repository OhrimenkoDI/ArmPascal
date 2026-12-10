"""Resolve explicit Word casts of proven binary32 expressions."""

from .callback_project import Module
from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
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
    for dependency, _ in module.imports:
        owners = [owner for owner in getattr(project, 'modules', ()) if owner.is_unit and owner.name == dependency]
        if len(owners) != 1 or BUILTINS.intersection(public_names(owners[0])):
            return []

    def unresolved(_index, reason):
        raise ValueError(reason)

    try:
        scopes = ScalarScopes(module, FLOAT_TYPES, unresolved)
    except ValueError:
        return []

    edits = []
    for call in calls:
        spans = argument_spans(keys, call + 1)
        if len(spans) != 1:
            continue
        first, end = spans[0]
        if any(start < tokens[end].end and stop > tokens[call].start for start, stop, _ in existing_edits):
            continue
        variables = []
        literals = []
        for i in range(first, end):
            if tokens[i].kind == 'id':
                variables.append(i)
            elif tokens[i].kind == 'real_number':
                literals.append(i)
            elif keys[i] not in REAL_OPERATORS:
                break
        else:
            if not variables:
                continue
            try:
                for i in variables:
                    scopes.resolve(i)
            except ValueError:
                continue
            edits.append((tokens[call].start, tokens[call].end, 'MikroCompat.MikroSingleToWord'))
            for i in literals:
                value = tokens[i]
                edits.append((value.start, value.end, f'System.Single({value.text})'))
    return edits
