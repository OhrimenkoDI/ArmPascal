"""Recognize the two measured manual-stop flag stores in the Shuttle layout."""

from .goz_shuttle_dtcm import OVERLAYS, WINDOW_START


MANUAL_STOP = 'msmanemerstop'


def verified_manual_stop_stores(consumer, bindings, owners):
    if consumer.name != 'utranslate' or not consumer.is_unit:
        return frozenset()
    owner = owners.get(MANUAL_STOP)
    binding = bindings.get(MANUAL_STOP)
    if owner is None or owner.name != 'uperf' or binding is None:
        return frozenset()
    if (binding.register, binding.address, binding.ram_width, binding.bit, binding.ram_symbol) != (
            'MAINSTATUS', WINDOW_START + OVERLAYS['mainstatus'][0], 32, 0, None):
        return frozenset()
    start, end = binding.declaration_start, binding.declaration_end
    if owner.keys[start:end + 1] != [MANUAL_STOP, ':', 'sbit', 'at', 'mainstatus', '.', '0', ';']:
        return frozenset()
    observed = [i for i, key in enumerate(consumer.keys) if key == MANUAL_STOP]
    if len(observed) != 2 or not all(i and consumer.keys[i - 1] == 'begin' for i in observed):
        return frozenset()
    established = ([MANUAL_STOP, ':=', '1', ';', 'exit', ';', 'end', ';'],
                   [MANUAL_STOP, ':=', '0', ';', 'end', ';'])
    if any(consumer.keys[i:i + len(shape)] != shape for i, shape in zip(observed, established, strict=True)):
        return frozenset()
    return frozenset((MANUAL_STOP,))
