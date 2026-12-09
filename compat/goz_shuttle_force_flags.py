"""Recognize the measured fixed Force flag forms in Shuttle."""

from .const_pointers import enum_declarations
from .goz_shuttle_dtcm import OVERLAYS, WINDOW_START
from .records import record_definitions
from .scoped_aliases import declared_names


FORCE_BITS = {'forceliftbit': 23, 'forcemovebit': 22, 'forceuartbit': 21}
UART_INITIALIZATION = ['inpuartmask', ':=', '0', ';', 'inpuartuser', ':=', 'inpuartphys', ';']
UART_FIELDS = {'inpuartmask', 'inpuartuser', 'inpuartphys'}


def verified_force_flag_accesses(consumer, bindings, owners, visible_units):
    if consumer.name != 'utranslate' or not consumer.is_unit:
        return frozenset()
    return frozenset(name for name, bit in FORCE_BITS.items()
                     if matches_forms(consumer, bindings.get(name), owners.get(name), visible_units, name, bit))


def matches_forms(consumer, binding, owner, visible_units, name, bit):
    if owner is None or owner.name != 'uperf' or binding is None:
        return False
    if (binding.register, binding.address, binding.ram_width, binding.bit, binding.ram_symbol) != (
            'MAINSTATUS', WINDOW_START + OVERLAYS['mainstatus'][0], 32, bit, None):
        return False
    start, end = binding.declaration_start, binding.declaration_end
    if owner.keys[start:end + 1] != [name, ':', 'sbit', 'at', 'mainstatus', '.', str(bit), ';']:
        return False
    uart = name == 'forceuartbit'
    if uart and not _uart_fields_are_visible(consumer, owner, visible_units):
        return False
    guard = ['if', name, '=', '0', 'then', 'exit', ';']
    pair = ['if', 'bval', '=', '1', 'then', 'begin', name, ':=', '1', ';']
    if uart:
        pair.extend(UART_INITIALIZATION)
    pair.extend(('end', 'else', 'begin', name, ':=', '0', ';', 'end', ';', 'exit', ';'))
    references = [i for i, key in enumerate(consumer.keys) if key == name]
    stores = [i for i in references if consumer.keys[i - 1:i + len(guard) - 1] != guard]
    expects_guards = not uart
    has_guards = len(references) != len(stores)
    if len(stores) != 2 or has_guards != expects_guards:
        return False
    first = stores[0] - 6
    return first >= 0 and consumer.keys[first:first + len(pair)] == pair


def _uart_fields_are_visible(consumer, owner, visible_units):
    return (UART_FIELDS <= _uart_names(owner, public_only=True)
            and not _uart_names(consumer)
            and not any(_uart_names(unit, public_only=True) for unit in visible_units if unit is not owner))


def _uart_names(module, *, public_only=False):
    names = [index for index in declared_names(module) | enum_declarations(module)
             if module.keys[index] in UART_FIELDS and (not public_only or module.public(index))]
    if not names:
        return set()
    records = record_definitions(module.tokens, {})
    # Fields of the uMainVar.tMainVar record do not shadow the bare uPerf aliases.
    return {module.keys[index] for index in names
            if not any(record['start'] < index < record['end'] for record in records)}
