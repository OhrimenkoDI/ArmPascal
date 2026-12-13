"""Narrowly recognize legacy DWord address values on a 32-bit target."""
from .callback_project import Module
from .capacities import CapacityConstants
from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .record_members import has_storage_modifier
from .sbit_bindings import public_names
from .sbit_calls import argument_spans
from .scoped_aliases import declared_names


BOUNDARIES = {'begin',';','then','else','do','repeat',':'}
POINTERS = {'byte':'System.PByte', 'dword':'System.PLongWord'}
RESERVED = {'system','byte','dword','pointer','mikrocompat'}


def unsupported(index, reason):
    raise ValueError(reason)


def lower_address_values(tokens, path, target, project, edits):
    if target != 'STM32H743VI':
        return []
    keys = [t.text.lower() for t in tokens]
    if ('dword' not in keys or ('^' not in keys and 'memcpy' not in keys)
            or {'with','operator','object','class','overload'}.intersection(keys)):
        return []
    module = Module(tokens,path)
    enums = {keys[i] for i in enum_declarations(module)}
    visible = {keys[i] for i in declared_names(module)} | enums | {module.name}
    imported = set()
    for name, _ in module.imports:
        matches = [m for m in getattr(project,'modules',()) if m.name == name and m.is_unit]
        if len(matches) != 1:
            return []
        imported.update(public_names(matches[0]))
    if RESERVED & (visible | imported):
        return []
    try:
        scopes = ScalarScopes(module, {'dword':'dword','byte':'byte'}, unsupported)
    except ValueError:
        return []
    constants = None

    def scalar(i, kind):
        if tokens[i].kind != 'id' or keys[i] in enums:
            return False
        try:
            binding = scopes.resolve(i)
        except ValueError:
            return False
        return (binding.kind == kind and binding.storage in ('local','value-parameter')
                and not has_storage_modifier(module,binding.declaration))

    def address_expression(first, stop):
        nonlocal constants
        if stop == first+1:
            return scalar(first,'dword')
        if (stop != first+6 or keys[first+1] != '(' or keys[first+3:first+5] != [')','+']
                or keys[first] in imported | enums or keys[first+5] in enums):
            return False
        # A single direct call to a local implementation. Do not copy or
        # reorder its argument when converting the result to Pointer.
        matches = scopes.names.get(keys[first], ())
        if len(matches) != 1:
            return False
        decl = matches[0].declaration
        if (decl >= first or decl not in scopes.bodies or keys[decl-1] != 'function'
                or keys[decl+1] != '(' or tokens[decl+2].kind != 'id'
                or keys[decl+3:decl+9] != [':','byte',')',':','dword',';']):
            return False
        arg = first+2
        if not (scalar(arg,'byte') or (tokens[arg].kind == 'number'
                and keys[arg].isdecimal() and len(keys[arg]) <= 3 and int(keys[arg]) <= 255)):
            return False
        if constants is None:
            constants = CapacityConstants(tokens)
        try:
            constants.expression(first+5,stop)
        except ValueError:
            return False
        return True

    result = []
    for i in range(1,len(keys)-3):
        if keys[i-1] not in BOUNDARIES or tokens[i].kind != 'id':
            continue
        if (keys[i+1] == ':=' and keys[i+3] in (';','end','else')
                and scalar(i+2,'dword') and keys[i] not in enums):
            local = [b for b in scopes.names.get(keys[i],()) if b.scope == scopes.owners[i]]
            if len(local) != 1 or local[0].storage != 'local':
                continue
            decl = local[0].declaration
            if (decl >= i or keys[decl+1:decl+3] != [':','^'] or keys[decl+4:decl+5] != [';']
                    or keys[decl+3] not in POINTERS or has_storage_modifier(module,decl)):
                continue
            cast, first, stop = POINTERS[keys[decl+3]], i+2, i+3
        elif (keys[i:i+2] == ['memcpy','(']
              and not {'memcpy','mikromemcpy'}.intersection(visible | imported)):
            args = argument_spans(keys,i+1)
            if len(args) != 3 or not address_expression(*args[1]):
                continue
            first, stop = args[1]
            cast = 'System.Pointer'
        else:
            continue
        start, end = tokens[first].start, tokens[stop-1].end
        if any(left < end and right > start for left,right,_ in edits):
            continue
        result.extend(((start,start,cast+'('),(end,end,')')))
    return result
