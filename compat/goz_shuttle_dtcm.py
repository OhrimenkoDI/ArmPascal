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
