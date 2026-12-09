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
TIM9_CLOCK_ENABLE = 'apcf767timersapb2enr'
TIM9_BASE = 0x40014000
REGISTERS.update({f'tim9_{name}':TIM9_BASE+offset for name,offset in OFFSETS.items()
                  if name in ('cr1','dier','cnt','psc','arr','ccr1')})
REGISTERS['tim9_ccr2'] = TIM9_BASE+0x38
REGISTERS.update({f'tim3_ccr{channel}':TIMERS[3]+0x30+4*channel for channel in (2,3,4)})
ENCODER_TIMERS = {1:0x40010000, 3:TIMERS[3], 4:TIMERS[4], 8:0x40010400}
ENCODER_OFFSETS = {'smcr':0x08, 'ccmr1_input':0x18}
ENCODER_FIELDS = {
    'smcr':{'sms0':0, 'sms1':1, 'sms2':2, 'ts0':4, 'ts1':5, 'ts2':6},
    'ccer':{'cc1p':1, 'cc1np':3, 'cc2p':5, 'cc2np':7},
    'ccmr1_input':{'cc1s0':0, 'cc1s1':1, 'cc2s0':8, 'cc2s1':9},
}
ENCODER_FIELDS['ccmr1_input'].update({f'ic{channel}f{bit}':start+bit
                                     for channel,start in ((1,4),(2,12)) for bit in range(4)})
ENCODER_BINDINGS = {(f'tim{timer}_{register}',field):bit for timer in ENCODER_TIMERS
                    for register,fields in ENCODER_FIELDS.items() for field,bit in fields.items()}
for timer,base in ENCODER_TIMERS.items():
    REGISTERS.update({f'tim{timer}_{register}':base+offset for register,offset in ENCODER_OFFSETS.items()})
    if timer in (1,8):
        REGISTERS.update({f'tim{timer}_{register}':base+offset for register,offset in OFFSETS.items()})
STATUS_PRESERVE = 0x1E5E
TIM1_STATUS_PRESERVE = 0x33FFE
FIELDS = {'cen':('cr1',0), 'dir':('cr1',4), 'arpe':('cr1',7),
          'uie':('dier',0), 'uif':('sr',0), 'cc1p':('ccer',1)}
ALIASES = {f'{field}_tim{timer}_{register}_bit':(f'tim{timer}_{register}',bit)
           for timer in TIMERS for field,(register,bit) in FIELDS.items()}
CLOCK_BITS = {f'tim{timer}en_bit':(CLOCK_ENABLE,timer-2) for timer in TIMERS}
ALIASES.update(CLOCK_BITS)
ALIASES.update({f'cc{channel}if_tim3_sr_bit':('tim3_sr',channel) for channel in range(1,5)})
ALIASES['uif_bit']=('tim1_sr',0)
ALIASES.update({'tim1en_bit':(TIM9_CLOCK_ENABLE,0),'tim8en_bit':(TIM9_CLOCK_ENABLE,1),
                'uif_tim8_sr_bit':('tim8_sr',0),'uif_tim1_sr_bit':('tim1_sr',0)})
ALIASES.update({'cen_tim9_cr1_bit':('tim9_cr1',0), 'arpe_tim9_cr1_bit':('tim9_cr1',7),
                'uie_tim9_dier_bit':('tim9_dier',0), 'tim9en_bit':(TIM9_CLOCK_ENABLE,16)})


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
        elif key == 'rcc_apb1enr' and keys[i+1:i+3] == ['.', 'tim3en']:
            selected.append((i,i+2,CLOCK_ENABLE,1))
        elif key in REGISTERS and keys[i+1:i+2]==['.'] and i+2<len(keys):
            field_name=keys[i+2]
            field=FIELDS.get(field_name)
            encoder=ENCODER_BINDINGS.get((key,field_name))
            if encoder is not None:
                selected.append((i,i+2,key,encoder))
            elif field and key.endswith('_'+field[0]) and (
                    field_name!='cen' or key in ('tim1_cr1','tim4_cr1','tim8_cr1')):
                selected.append((i,i+2,key,field[1]))
    if not selected:
        return [],set()

    def fail(i,reason):
        raise CompatibilityError(path,tokens[i],'MP022','F767 timer bit '+reason)

    protected={UNIT.lower(),'system',CLOCK_ENABLE,TIM9_CLOCK_ENABLE} | {keys[first] for first,_,_,_ in selected}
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
                    fail(first,'is a write-zero-to-clear status flag')
                preserve=TIM1_STATUS_PRESERVE if register in ('tim1_sr','tim8_sr') else STATUS_PRESERVE
                code=f'{use} := ${((preserve | 1) & ~mask):04X}'
            else:
                rhs=f'{use} or ${mask:X}' if value=='1' else f'{use} and not System.LongWord(${mask:X})'
                code=f'{use} := {rhs}'
            end=last+2
        else:
            if not register.endswith('_sr') or previous!='if' or keys[last+1:last+2]!=['then']:
                fail(first,'reads require an explicit supported flag condition')
            code=f'(({use} and ${mask:X}) <> 0)'
            end=last
        edits.append((tokens[first].start,tokens[end].end,code))
        covered.add(tokens[first].start)
    return edits,covered


def plan_aero_timers_init(inputs, texts, edits, applied):
    from .eth_mmio_f767 import pin_sources

    fix = 'aero15t-timers-init'
    sha = '1511fb30a49504c5e5b8b505619dfc9a0b406c8f840a0190f73045869912556a'

    def fail(reason):
        raise ValueError(f'FIX001: {fix} {reason}')

    paths = pin_sources(inputs, texts, {'utimers':sha}, fail)
    path, source = next((path,text) for path,text in zip(inputs,texts) if str(path) == paths['utimers'])
    after_implementation = 'implementation'
    assignment = 'Timer5msSet:=0;'
    if source.count(after_implementation) != 1 or source.count(assignment) != 1:
        fail('requires the original timer Boolean initialization')
    change = source.index(assignment) + len(assignment)-2
    implementation = source.index(after_implementation)
    edits.setdefault(path,[]).extend(((change,change+1,'False'),
                                     (implementation,implementation,'{$OPTIMIZATION NOCSE} ')))
    applied.append({'id':fix,'stage':'frontend','version':1,'source':str(path),'sha256':sha,
                    'behavior':'Initialize the Boolean explicitly and keep timer flag reads separate'})
