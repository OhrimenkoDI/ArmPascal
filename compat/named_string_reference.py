"""Pass named ASCII constants only to proved read-only fixed-string formals."""
from .const_pointers import enum_declarations
from .imported_fixed_literals import UNSUPPORTED, RESERVED
from .ram_scopes import ScalarScopes
from .sbit_bindings import named_with_scopes, public_names
from .sbit_calls import argument_spans
from .string_var_literals import unsupported


def formal(module, start):
    keys, tokens = module.keys, module.tokens
    if (keys[start:start+1] != ['var'] or keys[start+2:start+5] != [':','string','[']
            or keys[start+6:start+7] != [']'] or tokens[start+1].kind != 'id'):
        return None
    size = keys[start+5]
    if size.isdecimal() and len(size) <= 3 and 1 <= int(size) <= 255:
        return int(size)


def relay(scopes, call, capacity):
    """One direct local procedure, first parameter by reference, scalar tail."""
    module = scopes.module
    keys, tokens = module.keys, module.tokens
    if keys[call-1] not in ('begin',';','then','else','do','repeat',':'):
        return False
    bindings = scopes.names.get(keys[call], ())
    if len(bindings) != 1:
        return False
    proc = bindings[0].declaration
    if (proc >= call or proc not in scopes.bodies or keys[proc-1] != 'procedure'
            or keys[proc+1] != '(' or formal(module, proc+2) != capacity):
        return False
    args = argument_spans(keys, call+1)
    if not args or args[0] != (call+2,call+3) or len(args) > 8:
        return False
    end = proc+9
    for _ in args[1:]:
        if (end+3 >= len(keys) or keys[end] != ';' or tokens[end+1].kind != 'id'
                or keys[end+2] != ':' or keys[end+3] not in ('byte','word','dword')):
            return False
        end += 4
    return (keys[end:end+2] == [')',';']
            and readonly(scopes, proc, proc+3, capacity, allow_relay=False))


def readonly(scopes, routine, parameter, capacity, *, allow_relay):
    module = scopes.module
    keys = module.keys
    begin, end = scopes.bodies[routine]
    name = keys[parameter]
    if any(key in ('with','absolute','asm') for key in keys[routine: end]):
        return False
    # Reject aliases or redeclarations before the executable part as well.
    if name in keys[parameter+1:begin]:
        return False
    for i in range(begin+1, end):
        if keys[i] != name:
            continue
        if (keys[i-2:i] in (['strlen','('], ['length','(']) and keys[i+1] == ')'
                and keys[i-3] not in ('.','@')):
            continue
        if (keys[i-1] == ':=' and keys[i+1] == '[' and keys[i+3:i+4] == [']']
                and keys[i+4:i+5] in ([';'], ['end'], ['else'])
                and module.tokens[i+2].kind in ('number','id')):
            continue
        if allow_relay and keys[i-1] == '(' and relay(scopes, i-2, capacity):
            continue
        return False
    return True


def signature(owner, name, project):
    keys = owner.keys
    indices = sorted({i for i in owner.declarations if keys[i] == name})
    if len(indices) != 2 or UNSUPPORTED.intersection(keys):
        return None
    public, impl = indices
    if not owner.public(public) or owner.public(impl):
        return None
    for i in indices:
        if (keys[i-1] != 'function' or keys[i+1] != '(' or keys[i+9:i+10] != [';']
                or keys[i+17:i+21] != [')',':','boolean',';']
                or not formal(owner, i+2) or not formal(owner, i+10)):
            return None
    if keys[public:public+21] != keys[impl:impl+21]:
        return None
    try:
        scopes = ScalarScopes(owner, {}, unsupported)
    except ValueError:
        return None
    sensitive = RESERVED | {'length','strlen'}
    enums = {keys[i] for i in enum_declarations(owner)}
    if (impl not in scopes.bodies or sensitive.intersection(scopes.names)
            or enums.intersection(sensitive | set(scopes.names))):
        return None
    for dependency, _ in owner.imports:
        units = [m for m in project.modules if m.name == dependency and m.is_unit]
        if len(units) != 1 or sensitive.intersection(public_names(units[0])):
            return None
    size = formal(owner, impl+10)
    if readonly(scopes, impl, impl+11, size, allow_relay=True):
        return formal(owner, impl+2), size


def calls(module, project):
    """Use the same binding proof for literal discovery and lowering."""
    if not project or not module.imports:
        return
    keys, tokens = module.keys, module.tokens
    sites = [i for i in range(1,len(keys)-6)
             if keys[i-1]=='if' and keys[i+1]=='(' and keys[i+3]==','
             and keys[i+5:i+7]==[')','then']
             and all(tokens[j].kind=='id' for j in (i,i+2,i+4))]
    if not sites or UNSUPPORTED.intersection(keys):
        return
    ranges = named_with_scopes(module)
    if ranges is None:
        return
    try:
        scopes = ScalarScopes(module, {}, unsupported)
    except ValueError:
        return
    placement = min(scopes.bodies)-1 if scopes.bodies else next(
        (i for i,key in enumerate(keys) if key=='begin' and not module.is_unit), len(keys))
    local = set(scopes.names) | {keys[j] for j in enum_declarations(module)} | {module.name}
    owners = []
    for dependency, position in module.imports:
        units = [m for m in project.modules if m.is_unit and m.name == dependency]
        if len(units) != 1 or position >= placement or dependency in local:
            return
        owners.append((units[0], public_names(units[0])))
    reserved = set(keys).union(*(names for _,names in owners))
    for i in sites:
        if (i <= placement or keys[i] in local
                or any(start <= i <= end for start,end in ranges)):
            continue
        visible = [unit for unit,names in owners if keys[i] in names]
        if len(visible) != 1:
            continue
        owner, = visible
        sizes = signature(owner, keys[i], project)
        if sizes:
            yield i, placement, owner, sizes, reserved


def constant_edits(module, project, constants, variables):
    from .frontend import CompatibilityError
    from .string_literal_constants import LiteralStringConstants

    keys, tokens = module.keys, module.tokens
    edits, materialized = [], {}
    for call, placement, owner, (first, size), reserved in calls(module, project):
        variable = variables.get(keys[call+2])
        if (not variable or variable.readonly or variable.character_array
                or variable.capacity != first or keys[call+4] in variables):
            continue
        token = tokens[call+4]
        try:
            value = LiteralStringConstants(module, project, constants).literal(token)
        except ValueError:
            continue
        if len(value) > size:
            raise CompatibilityError(module.path, token, 'MP016',
                                     f'Named string has {len(value)} bytes, but capacity is {size}')
        key = owner.name, size, keys[call+4]
        if key not in materialized:
            number = len(materialized)
            while any(f'__apcconstref{number}{suffix}' in reserved for suffix in ('','ptr')):
                number += 1
            name = f'__APCConstRef{number}'
            reserved.update((name.lower(), name.lower()+'ptr'))
            kind = f'{owner.tokens[1].text}.__APCString{size}'
            data = ','.join(str(ord(c)) for c in value.ljust(size+1, chr(0)))
            text = f'type {name}Ptr = ^{kind}; const {name}: {kind} = ({data}); '
            at = tokens[placement].start
            edits.append((at, at, text))
            materialized[key] = f'{name}Ptr(@{name})^'
        edits.append((token.start,token.end,materialized[key]))
    return edits
