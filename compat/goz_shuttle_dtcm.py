"""Validate the independently measured GOZ-Shuttle fixed MainVar layout."""

import hashlib

from .absolute_ram import SCALARS, TARGET, WINDOW_START, bind_absolute_ram
from .scoped_aliases import declared_names


PROFILE = 'goz-shuttle'
WINDOW_END = 0x2000F424
RECORD_BYTES = WINDOW_END - WINDOW_START
TYPE_TOKENS_SHA256 = 'ca01d029bc9a72747a49e1595826d6c3461c1203c5abf3a7c87c1797679f5ebe'
OVERLAYS = {
    name.casefold(): (index * 4, 'dword') for index, name in enumerate(
        'MainStatus InpPhys InpProg InpMask InpUser OutPhys OutProg OutMask OutUser '
        'InpUARTPhys InpUARTProg InpUARTMask InpUARTUser'.split())
}
OVERLAYS.update({'winstate': (52, 'word'), 'winstateind': (54, 'integer'),
                 'wincontrol': (56, 'word'), 'wincontrolind': (58, 'integer'),
                 'ssafetyfailure': (3, 'byte')})


def fail(reason):
    raise ValueError(f'DTCM001: --dtcm-layout {PROFILE} {reason}')


def find_unit(modules, name):
    matches = [module for module in modules if module.name == name and module.is_unit]
    if len(matches) != 1:
        fail(f'requires exactly one {name} source unit')
    return matches[0]


def single_public_declaration(module, declarations, name):
    matches = [index for index in declarations if module.keys[index] == name]
    if len(matches) != 1 or not module.public(matches[0]):
        fail(f'requires one public declaration of {module.name}.{name}')
    return matches[0]


def verify_project(profile, target, modules):
    """Return the verified record owner's path, or None for the normal layout."""
    if profile is None:
        return None
    if profile != PROFILE or target != TARGET:
        fail(f'requires the {PROFILE} profile with {TARGET}')
    owner = find_unit(modules, 'umainvar')
    aliases = find_unit(modules, 'uperf')
    declaration = single_public_declaration(owner, declared_names(owner), 'mainvar')
    record = ['var', 'mainvar', ':', 'tmainvar', ';', 'absolute', '0x2000f000', ';']
    start = next((index for index, key in enumerate(owner.keys[:declaration]) if key == 'const'), None)
    if start is None or owner.keys[declaration - 1:declaration + 7] != record:
        fail('requires the verified fixed uMainVar.MainVar declaration')
    fingerprint = hashlib.sha256(' '.join(owner.keys[start:declaration - 1]).encode('utf-8')).hexdigest()
    if fingerprint != TYPE_TOKENS_SHA256:
        fail('requires the measured tMainVar declaration and its local types and constants')

    overlay_declarations = declared_names(aliases)
    for name, (_, kind) in OVERLAYS.items():
        index = single_public_declaration(aliases, overlay_declarations, name)
        if aliases.keys[index + 1:index + 3] != [':', kind]:
            fail(f'requires the verified scalar type of uPerf.{name}')
    expected = {name.upper(): (WINDOW_START + offset, SCALARS[kind][0] * 8)
                for name, (offset, kind) in OVERLAYS.items()}
    bindings, _, covered, an_overlay_record = bind_absolute_ram(aliases.tokens, aliases.path, target)
    if bindings != expected or len(covered) != len(expected) or an_overlay_record:
        fail('requires exactly the 18 verified uPerf scalar overlays')

    for module in modules:
        if module is aliases:
            continue
        bindings, _, covered, has_record = bind_absolute_ram(module.tokens, module.path, target)
        if module is owner:
            if bindings or len(covered) != 1 or not has_record:
                fail('requires uMainVar.MainVar to be the single fixed storage declaration of its unit')
        elif covered:
            fail(f'found an extra fixed storage declaration in {module.name}')
    return owner.path


def verified_outprog_clears(consumer, bindings, owners):
    """Recognize the two original uTranslate stores outside its checked WITH scopes."""
    if consumer.name != 'utranslate' or not consumer.is_unit:
        return frozenset()
    right, left = 'dcdriveright', 'dcdriveleft'
    expected = ((right, 'xp15_o1', 24), (left, 'xp15_o2', 25))
    at = [i for i, key in enumerate(consumer.keys) if key in (right, left)]
    block = [right, ':=', '0', ';', left, ':=', '0', ';']
    if (len(at) != 2 or at[1] != at[0] + 4 or at[0] == 0
            or consumer.keys[at[0] - 1] not in ('begin', ';')
            or consumer.keys[at[0]:at[0] + len(block)] != block):
        return frozenset()
    for name, chain_name, bit in expected:
        owner = owners.get(name)
        binding = bindings.get(name)
        if owner is None or owner.name != 'uperf' or binding is None:
            return frozenset()
        if (binding.register, binding.address, binding.ram_width, binding.bit, binding.ram_symbol) != (
                'OUTPROG', WINDOW_START + OVERLAYS['outprog'][0], 32, bit, None):
            return frozenset()
        start, end = binding.declaration_start, binding.declaration_end
        if owner.keys[start:end + 1] != [name, ':', 'sbit', 'at', chain_name, ';']:
            return frozenset()
        direct = [index for index in declared_names(owner) if owner.keys[index] == chain_name]
        if (len(direct) != 1 or not owner.public(direct[0]) or direct[0] >= start
                or owner.keys[direct[0]:direct[0] + 8] !=
                   [chain_name, ':', 'sbit', 'at', 'outprog', '.', str(bit), ';']):
            return frozenset()
    return frozenset((right, left))
