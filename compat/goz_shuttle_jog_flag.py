"""Recognize the three measured sJOGLIFTBit stores in uTranslate."""

from .goz_shuttle_dtcm import OVERLAYS, WINDOW_START


JOG_FLAG = 'sjogliftbit'
STATE_FIELD = ['jogposition', '.', 'stateok', ':=']
SHAPES = ([JOG_FLAG, ':=', '1', ';', *STATE_FIELD, '10', ';', 'exit', ';', 'end', 'else'],
          [JOG_FLAG, ':=', '1', ';', *STATE_FIELD, '100', ';', 'exit', ';', 'end', 'else', 'begin'],
          [JOG_FLAG, ':=', '0', ';', *STATE_FIELD, '0', ';', 'jogposition', '.', 'tom', ':=', '0', ';', 'end', ';'])


def verified_jog_stores(consumer, bindings, owners):
    if consumer.name != 'utranslate' or not consumer.is_unit:
        return frozenset()
    owner = owners.get(JOG_FLAG)
    binding = bindings.get(JOG_FLAG)
    if owner is None or owner.name != 'uperf' or binding is None:
        return frozenset()
    if (binding.register, binding.address, binding.ram_width, binding.bit, binding.ram_symbol) != (
            'MAINSTATUS', WINDOW_START + OVERLAYS['mainstatus'][0], 32, 17, None):
        return frozenset()
    start, end = binding.declaration_start, binding.declaration_end
    if owner.keys[start:end + 1] != [JOG_FLAG, ':', 'sbit', 'at', 'mainstatus', '.', '17', ';']:
        return frozenset()
    occurrences = [i for i, key in enumerate(consumer.keys) if key == JOG_FLAG]
    if len(occurrences) != len(SHAPES) or not all(i and consumer.keys[i-1] == 'begin' for i in occurrences):
        return frozenset()
    if any(consumer.keys[i:i + len(shape)] != shape for i, shape in zip(occurrences, SHAPES, strict=True)):
        return frozenset()
    return frozenset((JOG_FLAG,))
