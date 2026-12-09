"""Recognize the archived GOZ-G2T uTranslate fixed RAM flag groups."""

from .absolute_ram import WINDOW_START
from .goz_g2t_manual_stop import TRACK_ASSIGNMENTS
from .ram_scopes import ScalarScopes
from .sbit_bindings import public_names
from .scoped_aliases import declared_names


# Alias, direct sbit in uPerf, bit in OutProg, and exact right-hand operand.
RESET_OUTPUTS = (
    ('oxuz1_parset', 'uz1_o3', 6, '0'),
    ('ox1frontup', 'xp10_o1', 8, '0'),
    ('ox1frontdn', 'xp10_o2', 9, '0'),
    ('ox2backup', 'xp10_o3', 10, '0'),
    ('ox2backdn', 'xp10_o4', 11, '0'),
    ('oxuz1_servoon', 'uz1_o2', 5, '0'),
    ('oxuz2_servoon', 'uz2_o2', 13, '0'),
    ('oxuz3_servoon', 'uz3_o2', 21, '0'),
    ('oxuz4_servoon', 'uz4_o2', 29, '0'),
    ('xp11_srv1', 'xp11_o1', 16, 'boolean ( 0 )'),
    ('xp11_srv234', 'xp11_o2', 17, 'boolean ( 0 )'),
)
SHUTDOWN_OUTPUTS = (
    ('oxk1_start', 'xp9_o4', 3, '0'),
    ('oxk1_akb', 'xp9_o3', 2, '0'),
)
# Flag, bit in MainStatus, and setup following the set operation.
FORCE_FLAGS = (
    ('sforcemovebit', 22, ''),
    ('sforceoutbit', 21, 'outmask := 0 ; outuser := outprog ;'),
    ('sforceinpbit', 20, 'inpmask := 0 ; inpuser := inpphys ;'),
)


def fixed_flag(binding, owner, root, offset, bit, intermediary=None):
    if owner is None or owner.name != 'uperf' or binding is None:
        return False
    if (binding.register, binding.address, binding.ram_width, binding.bit, binding.ram_symbol) != (
            root.upper(), WINDOW_START+offset, 32, bit, None):
        return False
    start, end = binding.declaration_start, binding.declaration_end
    storage = f'{root} . {bit}'.split()
    alias = [binding.name, ':', 'sbit', 'at', *(storage if intermediary is None else [intermediary]), ';']
    if owner.keys[start:end+1] != alias:
        return False
    if intermediary is None:
        return True
    declaration = [intermediary, ':', 'sbit', 'at', *storage, ';']
    return sum(owner.keys[i:i+len(declaration)] == declaration for i in range(owner.boundary)) == 1


def output_group(keys, bindings, owners, group, prefix, suffix):
    stores = ' '.join(f'{name} := {value} ;' for name,_,_,value in group)
    pattern = f'{prefix} {stores} {suffix}'.split()
    first = group[0][0]
    offset = pattern.index(first)
    locations = [i-offset for i,key in enumerate(keys) if key == first]
    if len(locations) != 1 or locations[0] < 0:
        return set()
    start, = locations
    if keys[start:start+len(pattern)] != pattern:
        return set()
    return {name for name, direct, bit, _ in group
            if keys.count(name) == 1 and fixed_flag(bindings.get(name), owners.get(name), 'outprog', 0x18, bit, direct)}


def force_flag(keys, binding, owner, name, bit, setup):
    if not fixed_flag(binding, owner, 'mainstatus', 0, bit):
        return False
    prefix = 'if bval = 1 then begin'.split()
    pair = prefix + f'{name} := 1 ; {setup} end else begin {name} := 0 ; end ; exit ;'.split()
    occurrences = [i for i,key in enumerate(keys) if key == name]
    if name == 'sforcemovebit':
        guard = f'if {name} = 0 then exit ;'.split()
        if len(occurrences) != 3 or occurrences[0] < 1:
            return False
        guard_start = occurrences[0]-1
        if keys[guard_start:guard_start+len(guard)] != guard:
            return False
        occurrences = occurrences[1:]
    if len(occurrences) != 2 or occurrences[0] < len(prefix):
        return False
    first = occurrences[0]-len(prefix)
    return keys[first:first+len(pair)] == pair


def unreachable_loadpg(consumer, binding, owner, visible_units):
    name = 'strackgoon'
    if not fixed_flag(binding, owner, 'mainstatus', 0, 1):
        return False
    keys = consumer.keys
    occurrences = [i for i,key in enumerate(keys) if key == name]
    if len(occurrences) != 6 or any(keys[i-6:i+8] !=
            'trst . primcount := 0 ; strackgoon := 0 ; tracksolve50 := 0 ;'.split() for i in occurrences):
        return False
    if any(keys[i] == 'exit' for i in declared_names(consumer)) or any(
            'exit' in public_names(unit) for unit in visible_units):
        return False

    def unsupported(_index, _message):
        raise ValueError

    try:
        scopes = ScalarScopes(consumer, {}, unsupported)
    except ValueError:
        return False
    owners = {scopes.owners[i] for i in occurrences}
    if len(owners) != 1:
        return False
    scope, = owners
    body = scopes.bodies.get(scope)
    if body is None:
        return False
    start, end = body
    prefix = 'procedure loadpg ( dval : word ) ; var i : integer ; begin exit ;'.split()
    return (keys[scope-1:start+3] == prefix and all(start+3 <= i < end for i in occurrences)
            and 'goto' not in keys[start:end])


def verified_translate_flags(consumer, bindings, owners, with_scopes, visible_units):
    if (consumer.name != 'utranslate' or not consumer.is_unit or len(with_scopes) != 2
            or any(consumer.keys[start:end+1] != TRACK_ASSIGNMENTS for start,end in with_scopes)):
        return frozenset()
    keys = consumer.keys
    approved = output_group(keys, bindings, owners, RESET_OUTPUTS, 'msmanemerstop := 0 ; ', 'end ;')
    approved |= output_group(keys, bindings, owners, SHUTDOWN_OUTPUTS, 'then begin ', 'end ;')
    approved.update(name for name,bit,setup in FORCE_FLAGS
                    if force_flag(keys, bindings.get(name), owners.get(name), name, bit, setup))
    if unreachable_loadpg(consumer, bindings.get('strackgoon'), owners.get('strackgoon'), visible_units):
        approved.add('strackgoon')
    return frozenset(approved)
