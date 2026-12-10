"""Bind legacy memory calls and Byte pointer casts in their pointer arguments."""

from .callback_project import Module
from .const_pointers import enum_declarations
from .sbit_bindings import public_names
from .sbit_calls import argument_spans
from .scoped_aliases import declared_names
from .with_scopes import structured_with_end


def byte_pointer_edits(tokens, keys, arguments, visible):
    edits = []
    for first, stop in arguments:
        if keys[first:first+3] != ['^', 'byte', '(']:
            continue
        cast = argument_spans(keys, first+2)
        if (len(cast) != 1 or cast[0][1] != stop-1
                or {'system', 'byte'}.intersection(visible)):
            return None
        edits.extend(((tokens[first].start, tokens[first].end, ''),
                      (tokens[first+1].start, tokens[first+1].end, 'System.PByte')))
    return edits


def lower_memory_calls(tokens, path, project=None):
    keys = [token.text.casefold() for token in tokens]
    calls = [index for index in range(1, len(keys)-1)
             if keys[index] in ('memset', 'memcpy') and keys[index+1] == '('
             and keys[index-1] in ('begin', ';', 'then', 'else', 'do', 'repeat', ':')]
    if not calls:
        return []

    module = Module(tokens, path)
    names = {keys[index] for index in declared_names(module) | enum_declarations(module)}
    if {'object', 'class'}.intersection(keys):
        return []
    imports = []
    for dependency, position in module.imports:
        matches = [owner for owner in getattr(project, 'modules', ())
                   if owner.is_unit and owner.name == dependency]
        if len(matches) != 1:
            return []
        first = module.boundary if module.is_unit and not module.public(position) else 0
        imports.append((first, public_names(matches[0])))
    with_ranges = [(index, structured_with_end(tokens, keys, index))
                   for index, key in enumerate(keys) if key == 'with']
    if any(stop is None for _, stop in with_ranges):
        return []

    edits = []
    for index in calls:
        if any(start <= index <= stop for start, stop in with_ranges):
            continue
        visible = names.union(*(exports for first, exports in imports if first <= index))
        routine = keys[index]
        if {routine, 'mikrocompat'}.intersection(visible):
            continue
        arguments = argument_spans(keys, index+1)
        if len(arguments) != 3:
            continue
        pointers = arguments[:2] if routine=='memcpy' else arguments[:1]
        casts = byte_pointer_edits(tokens, keys, pointers, visible)
        if casts is None:
            continue
        edits.extend(casts)
        if routine=='memset':
            name = tokens[index]
            edits.append((name.start, name.end, 'MikroCompat.MikroMemSet'))
    return edits
