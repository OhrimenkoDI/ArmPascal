"""Recognize the measured ForceLIFTBit and ForceMoveBit forms in Shuttle."""

from .goz_shuttle_dtcm import OVERLAYS, WINDOW_START


FORCE_BITS = {'forceliftbit': 23, 'forcemovebit': 22}


def verified_force_flag_accesses(consumer, bindings, owners):
    if consumer.name != 'utranslate' or not consumer.is_unit:
        return frozenset()
    return frozenset(name for name, bit in FORCE_BITS.items()
                     if matches_forms(consumer, bindings.get(name), owners.get(name), name, bit))


def matches_forms(consumer, binding, owner, name, bit):
    if owner is None or owner.name != 'uperf' or binding is None:
        return False
    if (binding.register, binding.address, binding.ram_width, binding.bit, binding.ram_symbol) != (
            'MAINSTATUS', WINDOW_START + OVERLAYS['mainstatus'][0], 32, bit, None):
        return False
    start, end = binding.declaration_start, binding.declaration_end
    if owner.keys[start:end + 1] != [name, ':', 'sbit', 'at', 'mainstatus', '.', str(bit), ';']:
        return False
    guard = ['if', name, '=', '0', 'then', 'exit', ';']
    pair = ['if', 'bval', '=', '1', 'then', 'begin', name, ':=', '1', ';', 'end', 'else',
            'begin', name, ':=', '0', ';', 'end', ';', 'exit', ';']
    references = [i for i, key in enumerate(consumer.keys) if key == name]
    stores = [i for i in references if consumer.keys[i - 1:i + len(guard) - 1] != guard]
    if len(stores) != 2 or len(references) == len(stores):
        return False
    first = stores[0] - 6
    if (first < 0 or stores[1] != first + 13
            or consumer.keys[first:first + len(pair)] != pair):
        return False
    return True
