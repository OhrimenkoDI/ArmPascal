"""Recognize the measured ForceLIFTBit forms in the Shuttle layout."""

from .goz_shuttle_dtcm import OVERLAYS, WINDOW_START


FORCE_LIFT = 'forceliftbit'
GUARD = ['if', FORCE_LIFT, '=', '0', 'then', 'exit', ';']
STORES = ['if', 'bval', '=', '1', 'then', 'begin', FORCE_LIFT, ':=', '1', ';', 'end', 'else',
          'begin', FORCE_LIFT, ':=', '0', ';', 'end', ';', 'exit', ';']


def verified_force_lift_accesses(consumer, bindings, owners):
    if consumer.name != 'utranslate' or not consumer.is_unit:
        return frozenset()
    owner = owners.get(FORCE_LIFT)
    binding = bindings.get(FORCE_LIFT)
    if owner is None or owner.name != 'uperf' or binding is None:
        return frozenset()
    if (binding.register, binding.address, binding.ram_width, binding.bit, binding.ram_symbol) != (
            'MAINSTATUS', WINDOW_START + OVERLAYS['mainstatus'][0], 32, 23, None):
        return frozenset()
    start, end = binding.declaration_start, binding.declaration_end
    if owner.keys[start:end + 1] != [FORCE_LIFT, ':', 'sbit', 'at', 'mainstatus', '.', '23', ';']:
        return frozenset()
    references = [i for i, key in enumerate(consumer.keys) if key == FORCE_LIFT]
    stores = [i for i in references if consumer.keys[i - 1:i + len(GUARD) - 1] != GUARD]
    if len(stores) != 2 or len(references) == len(stores):
        return frozenset()
    first = stores[0] - 6
    if (first < 0 or stores[1] != first + 13
            or consumer.keys[first:first + len(STORES)] != STORES):
        return frozenset()
    return frozenset((FORCE_LIFT,))
