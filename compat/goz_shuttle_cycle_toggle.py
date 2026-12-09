"""Recognize the measured sCycleRunEn self-toggle in the Shuttle layout."""

from .goz_shuttle_dtcm import OVERLAYS, WINDOW_START


CYCLE_FLAG = 'scyclerunen'
TOGGLE = [CYCLE_FLAG, ':=', 'not', CYCLE_FLAG, ';', 'exit', ';']


def verified_cycle_toggle(consumer, bindings, owners):
    if consumer.name != 'utranslate' or not consumer.is_unit:
        return frozenset()
    owner = owners.get(CYCLE_FLAG)
    binding = bindings.get(CYCLE_FLAG)
    if owner is None or owner.name != 'uperf' or binding is None:
        return frozenset()
    if (binding.register, binding.address, binding.ram_width, binding.bit, binding.ram_symbol) != (
            'MAINSTATUS', WINDOW_START + OVERLAYS['mainstatus'][0], 32, 16, None):
        return frozenset()
    start, end = binding.declaration_start, binding.declaration_end
    if owner.keys[start:end + 1] != [CYCLE_FLAG, ':', 'sbit', 'at', 'mainstatus', '.', '16', ';']:
        return frozenset()
    uses = [i for i, key in enumerate(consumer.keys) if key == CYCLE_FLAG]
    if len(uses) != 2 or uses[0] == 0 or consumer.keys[uses[0] - 1] not in ('begin', ';'):
        return frozenset()
    if consumer.keys[uses[0]:uses[0] + len(TOGGLE)] != TOGGLE:
        return frozenset()
    return frozenset((CYCLE_FLAG,))
