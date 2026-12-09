"""Checked STM32F767 TIM2 through TIM5 register words and bit operations."""

from .callback_project import Module
from .scoped_aliases import declared_names
from .sbit_bindings import named_with_scopes, public_names


TARGET = 'STM32F767ZI'
LIBRARY = 'timer-registers-f767'
UNIT = 'MikroTimerRegistersF767'
TIMERS = {2:0x40000000, 3:0x40000400, 4:0x40000800, 5:0x40000C00}
OFFSETS = {'cr1':0x00, 'dier':0x0C, 'sr':0x10, 'ccer':0x20, 'cnt':0x24,
           'psc':0x28, 'arr':0x2C, 'ccr1':0x34}
REGISTERS = {f'tim{timer}_{name}':address+offset for timer,address in TIMERS.items()
             for name,offset in OFFSETS.items()}
SNAPSHOT_FIELDS = frozenset(f'tim{timer}_{name}' for timer in TIMERS for name in ('cnt','arr'))
CLOCK_ENABLE = 'apcf767timersapb1enr'
STATUS_PRESERVE = 0x1E5E
FIELDS = {'cen':('cr1',0), 'dir':('cr1',4), 'arpe':('cr1',7),
          'uie':('dier',0), 'uif':('sr',0), 'cc1p':('ccer',1)}
ALIASES = {f'{field}_tim{timer}_{register}_bit':(f'tim{timer}_{register}',bit)
           for timer in TIMERS for field,(register,bit) in FIELDS.items()}
CLOCK_BITS = {f'tim{timer}en_bit':(CLOCK_ENABLE,timer-2) for timer in TIMERS}
ALIASES.update(CLOCK_BITS)


def lower_timer_bits(tokens,path,target,project,approved_with):
    if target!=TARGET:
        return [],set()
    from .frontend import CompatibilityError
    from .const_pointers import enum_declarations

    module=Module(tokens,path)
    keys=module.keys
    selected=[]
    for i,key in enumerate(keys):
        if key in ALIASES:
            register,bit=ALIASES[key]
            # Imported CEN reads continue through the established sbit checks.
            if key.startswith('cen_') and keys[i+1:i+2]!=[':=']:
                continue
            selected.append((i,i,register,bit))
        elif key in REGISTERS and keys[i+1:i+2]==['.'] and i+2<len(keys):
            field=FIELDS.get(keys[i+2])
            if field and key.endswith('_'+field[0]) and (keys[i+2]!='cen' or key=='tim4_cr1'):
                selected.append((i,i+2,key,field[1]))
    if not selected:
        return [],set()

    def fail(i,reason):
        raise CompatibilityError(path,tokens[i],'MP022','F767 timer bit '+reason)

    protected={UNIT.lower(),'system',CLOCK_ENABLE} | {keys[first] for first,_,_,_ in selected}
    declarations=declared_names(module) | enum_declarations(module)
    if module.name in protected or protected.intersection(keys[i] for i in declarations):
        fail(selected[0][0],'conflicts with a local declaration')
    for dependency,position in module.imports:
        candidates=[m for m in getattr(project,'modules',[]) if m.is_unit and m.name==dependency]
        if len(candidates)!=1 or protected.intersection(public_names(candidates[0])):
            fail(position,'requires unambiguous directly imported units')
    scopes=named_with_scopes(module,approved_with)
    if (scopes is None or any(key in ('class','object') for key in keys)
            or any(start<=first<=finish for start,finish in scopes for first,*_ in selected)):
        fail(selected[0][0],'requires a scope outside WITH/class/object')

    edits=[]
    covered=set()
    for first,last,register,bit in selected:
        previous=keys[first-1] if first else ''
        value_tokens=keys[last+1:last+4]
        use=f'{UNIT}.{register.upper()}'
        mask=1<<bit
        if value_tokens[:1]==[':=']:
            if (previous not in (';','begin','then','else','do','repeat',':')
                    or len(value_tokens)<3 or value_tokens[1] not in ('0','1')
                    or value_tokens[2] not in (';','end','else')):
                fail(first,'writes require a direct statement with literal 0 or 1')
            value=value_tokens[1]
            if register.endswith('_sr'):
                if value!='0':
                    fail(first,'UIF is a write-zero-to-clear flag')
                code=f'{use} := ${STATUS_PRESERVE:04X}'
            else:
                rhs=f'{use} or ${mask:X}' if value=='1' else f'{use} and not System.LongWord(${mask:X})'
                code=f'{use} := {rhs}'
            end=last+2
        else:
            if not register.endswith('_sr') or previous!='if' or keys[last+1:last+2]!=['then']:
                fail(first,'reads require an explicit supported flag condition')
            code=f'(({use} and 1) <> 0)'
            end=last
        edits.append((tokens[first].start,tokens[end].end,code))
        covered.add(tokens[first].start)
    return edits,covered
