"""Prove the three archived Shuttle direction writes in uTranslate."""

from .capacities import CapacityConstants
from .const_pointers import enum_declarations
from .record_members import public_plain_record
from .scoped_aliases import declared_names


DIRECTIONS = {
    'dirlift': ('dirtim3', 'GPIOA_ODR', 0x40020014, 15, 'srdlift', 'cdirup', 0),
    'dirleft': ('dirtim5', 'GPIOD_ODR', 0x40020C14, 15, 'srdl', 'cdirup', 0),
    'dirrigth': ('dirtim2', 'GPIOB_ODR', 0x40020414, 9, 'srdr', 'cdirdown', 1),
}
RAMP_PREFIX = 'vdiv : byte ; run_state : byte ; direction : byte ; drive0 : byte ;'.split()


def verified_direction_sources(consumer, bindings, defining_units, visible_units, project):
    from .sbit_bindings import public_names

    if consumer.name != 'utranslate' or not consumer.is_unit:
        return {}
    timers = [unit for unit in project.modules if unit.is_unit and unit.name == 'utimers']
    if len(timers) != 1:
        return {}
    timer, = timers
    timer_names = public_names(timer)
    local = {consumer.keys[i] for i in declared_names(consumer) | enum_declarations(consumer)}
    exported = {unit.name: public_names(unit) for unit in visible_units}
    result = {}
    for name, (timer_pin, register, address, bit, root, constant, value) in DIRECTIONS.items():
        owner, binding = defining_units.get(name), bindings.get(name)
        if owner is None or owner.name != 'udrivefunmit' or binding is None:
            continue
        if (binding.register, binding.address, binding.bit, binding.ram_width, binding.serial,
                binding.imported_gpio_alias) != (register, address, bit, 0, False, True):
            continue
        if owner.keys[binding.declaration_start:binding.declaration_end + 1] != [name, ':', 'sbit', 'at', timer_pin, ';']:
            continue
        if not any(dependency == timer.name and position < binding.declaration_start
                   for dependency, position in owner.imports):
            continue
        timer_decl = [timer_pin, ':', 'sbit', 'at', register.lower(), '.', str(bit), ';']
        if timer_pin not in timer_names or not any(timer.keys[i:i + len(timer_decl)] == timer_decl
                   for i in timer.declarations if timer.public(i)):
            continue
        form = [name, ':=', '(', root, '.', 'direction', '=', constant, ')', ';']
        uses = [i for i, key in enumerate(consumer.keys) if key == name]
        if len(uses) != 1 or not uses[0] or consumer.keys[uses[0] - 1] not in (';', 'begin'):
            continue
        use, = uses
        if consumer.keys[use:use + len(form)] != form:
            continue
        protected = {root, constant, owner.name, 'system'}
        if protected.intersection(local) or any(
                ({'system'} if unit is owner else protected).intersection(exported[unit.name])
                for unit in visible_units):
            continue
        matches = CapacityConstants(owner.tokens).definitions.get(constant, ())
        if len(matches) != 1:
            continue
        index, expression = matches[0]
        if (not owner.public(index) or expression != (index + 2, index + 3)
                or owner.keys[index + 2] != str(value)
                or any(owner.keys[i] == constant for i in enum_declarations(owner))):
            continue
        source = public_plain_record(owner, root, 'byte', project)
        if source is None:
            continue
        declaration, record = source
        start = record['start'] + 1
        if (record['name'] != 'tspeedrampdata'
                or owner.keys[start:start + len(RAMP_PREFIX)] != RAMP_PREFIX):
            continue
        result[name] = (f'{owner.tokens[1].text}.{owner.tokens[declaration].text}', value)
    return result
