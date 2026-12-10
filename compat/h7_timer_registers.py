"""Checked TIM2 register and bit access on STM32H743VI."""

from .callback_project import Module
from .h7_uart_dma_registers import render as render_registers
from .scoped_aliases import declared_names
from .sbit_bindings import named_with_scopes, public_names


LIBRARY = 'timer-registers-h7'
UNIT = 'MikroTimerRegistersH7'
TARGET = 'STM32H743VI'
BASE = 0x40000000
REGISTERS = {f'tim2_{name}':BASE+offset for name,offset in (
    ('cr1',0),('dier',0x0C),('sr',0x10),('egr',0x14),
    ('cnt',0x24),('psc',0x28),('arr',0x2C),('ccr1',0x34))}
ALIASES = {
    'cen_tim2_cr1_bit':('tim2_cr1',0),
    'dir_tim2_cr1_bit':('tim2_cr1',4),
    'arpe_tim2_cr1_bit':('tim2_cr1',7),
    'uie_tim2_dier_bit':('tim2_dier',0),
    'uif_tim2_sr_bit':('tim2_sr',0),
    'tim2en_bit':('rcc_apb1lenr',0),
}
MEMBERS = {
    ('tim2_cr1','cen'):ALIASES['cen_tim2_cr1_bit'],
    ('tim2_cr1','dir'):ALIASES['dir_tim2_cr1_bit'],
    ('tim2_cr1','arpe'):ALIASES['arpe_tim2_cr1_bit'],
    ('tim2_dier','uie'):ALIASES['uie_tim2_dier_bit'],
    ('tim2_sr','uif'):ALIASES['uif_tim2_sr_bit'],
    ('rcc_apb1lenr','tim2en'):ALIASES['tim2en_bit'],
}
# Other TIM2 W0C status bits: CC1..4IF, TIF and CC1..4OF.
KEEP_OTHER_FLAGS = 0x1E5E
OWNED = frozenset(REGISTERS) | frozenset(ALIASES)


def render():
    return render_registers(UNIT,REGISTERS)


def lower(tokens,path,project,approved_with):
    from .const_pointers import enum_declarations
    from .frontend import CompatibilityError

    module = Module(tokens,path)
    keys = module.keys
    selected = []
    for i,key in enumerate(keys):
        if keys[i+1:i+2]==['.'] and i+2<len(keys) and (binding:=MEMBERS.get((key,keys[i+2]))):
            selected.append((i,i+2,*binding))
        elif key in ALIASES:
            selected.append((i,i,*ALIASES[key]))
    if not selected:
        return [],set()

    def fail(i,reason):
        raise CompatibilityError(path,tokens[i],'MP022','H7 TIM2 '+reason)

    protected = {UNIT.lower(),'mikroclockregistersh7','mikrocompat','system'} | {keys[i] for i,*_ in selected}
    declarations = declared_names(module) | enum_declarations(module)
    if module.name in protected or protected.intersection(keys[i] for i in declarations):
        fail(selected[0][0],'conflicts with a local declaration')
    for dependency,position in module.imports:
        matches = [owner for owner in getattr(project,'modules',()) if owner.is_unit and owner.name==dependency]
        if len(matches)!=1 or protected.intersection(public_names(matches[0])):
            fail(position,'requires unambiguous directly imported units')
    ranges = named_with_scopes(module,approved_with)
    if (ranges is None or any(key in ('class','object') for key in keys)
            or any(start<=i<=end for i,*_ in selected for start,end in ranges)):
        fail(selected[0][0],'requires a scope outside WITH/class/object')

    edits,covered = [],set()
    for first,last,register,bit in selected:
        owner = 'MikroClockRegistersH7' if register=='rcc_apb1lenr' else UNIT
        address = f'@{owner}.{register.upper()}'
        load = f'MikroCompat.__APCVolatileLoad32({address})'
        store = f'MikroCompat.__APCVolatileStore32({address}, '
        mask = f'${1<<bit:X}'
        previous = keys[first-1] if first else ''
        following = keys[last+1:last+4]
        if following[:1]==[':=']:
            if (previous not in (';','begin','then','else','do','repeat',':')
                    or len(following)!=3 or following[1] not in ('0','1')
                    or following[2] not in (';','end','else')):
                fail(first,'bit writes require a direct literal assignment')
            set_bit = following[1]=='1'
            if register=='tim2_sr':
                if set_bit:
                    fail(first,'status bits clear on zero')
                code = f'{store}${KEEP_OTHER_FLAGS:X})'
            else:
                operation = f'or {mask}' if set_bit else f'and not System.LongWord({mask})'
                code = f'{store}{load} {operation})'
                if register=='rcc_apb1lenr' and set_bit:
                    code = f'begin {code}; {load} end'
            end = last+2
        elif register=='tim2_sr' and previous=='if' and following[:1]==['then']:
            code,end = f'(({load} and {mask}) <> 0)',last
        else:
            fail(first,'unsupported bit read')
        edits.append((tokens[first].start,tokens[end].end,code))
        covered.add(tokens[first].start)
    return edits,covered
