"""Pinned GPIO overlays and six address-only uses in GOZ-Window."""
import hashlib

from .eth_mmio_f767 import MODULES as ETHERNET_MODULES, TARGET, pin_sources


FIX = 'goz-window-gpio-mmio'
MODULES = {name:ETHERNET_MODULES[name] for name in ('hal_stm32f7xx','hal_ethernet')}
LAYOUTS = {
    'tgpio_typedef': '43481b16be0b2fea06b4ce26217d77a321d4e41f0f30f0e5a49481abca265afd',
    'tgpio_inittypedef': 'dcefa5cb8a0c17193f42123d51482766979b989711dda5aef699a4da97f69fc2',
    'tsyscfg_typedef': '8366aca207a7ab287a9799675420ade4266a7656dc46757364bfaa7be2231641',
}
PORTS = {port:0x40020000+index*0x400 for index,port in enumerate('abcdefg')}
OVERLAYS = (
    *((f'mmgpio{port}','tgpio_typedef',f'gpio{port}',address,port in 'abcg') for port,address in PORTS.items()),
    ('mmsyscfg','tsyscfg_typedef','syscfg',0x40013800,False),
    ('mmmco1_gpio_port','tgpio_typedef','gpioa',PORTS['a'],True),
    ('mmmco2_gpio_port','tgpio_typedef','gpioc',PORTS['c'],True),
)
SIGNATURE = '( gpiox : pgpio_typedef ; gpio_init : pgpio_inittypedef ) ;'.split()
GPIO_ALIASES = {name for name,_,_,_,_ in OVERLAYS}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs, source_texts):
    modules = pin_sources(inputs,source_texts,MODULES,fail)
    return {'id':FIX,'version':1,'source':modules['hal_stm32f7xx'],'sha256':MODULES['hal_stm32f7xx'],
            'requirements':{modules['hal_ethernet']:MODULES['hal_ethernet']},
            'behavior':'Preserve the six verified GPIO call addresses and remove unreferenced overlays'}


def declarations(keys):
    implementation = keys.index('implementation')
    for kind,digest in LAYOUTS.items():
        first = next((i for i in range(3,implementation) if keys[i:i+3] == [kind,'=','record']),None)
        if first is None:
            fail(f'requires the proven {kind} definition')
        last = next((i for i in range(first,implementation) if keys[i] == 'end'),implementation)
        data = ' '.join(keys[first:last+1]).encode('utf-8')
        if hashlib.sha256(data).hexdigest() != digest:
            fail(f'requires the proven {kind} layout')
    first = next((i for i in range(3,implementation) if keys[i] == 'mmgpioa'),None)
    if first is None or keys[first-1] not in ('var',';'):
        fail('requires the module-level GPIO and SYSCFG overlay declarations')
    bindings = []
    start = first
    for name,kind,base,address,keep in OVERLAYS:
        expected = [name,':',kind,';','absolute',base,';','volatile',';','sfr',';','far',';']
        stop = start+len(expected)
        if keys[start:stop] != expected:
            fail(f'requires the {name} declaration at {base}')
        bindings.append((start,stop,address,keep))
        start = stop
    definitions = (
        'pgpio_typedef = ^ tgpio_typedef ;',
        'pgpio_inittypedef = ^ tgpio_inittypedef ;',
        'periph_base : dword = 0x40000000 ;',
        'ahb1periph_base : dword = periph_base + 0x00020000 ;',
        'apb2periph_base : dword = periph_base + 0x00010000 ;',
        'syscfg : dword = apb2periph_base + 0x3800 ;',
        *(f'gpio{port} : dword = ahb1periph_base + 0x{address-PORTS["a"]:04x} ;'
          for port,address in PORTS.items()),
    )
    for definition in definitions:
        clause = definition.split()
        if sum(keys[i:i+len(clause)] == clause for i,key in enumerate(keys[:implementation]) if key == clause[0]) != 1:
            fail(f'requires the proven value of {clause[0]}')
    return bindings


def callers(keys, role, bindings=()):
    expected = ('mmmco1_gpio_port','mmmco2_gpio_port') if role == 'registers' else ('mmgpioa','mmgpiob','mmgpioc','gpiog')
    parameter = 'gpio_initstruct' if role == 'registers' else 'gpio_initstructure'
    seen = []
    port_g = None
    headers = 0
    aliases = {start for start,_,_,_ in bindings}
    for i,key in enumerate(keys):
        if key != 'hal_gpio_init':
            continue
        if keys[i-1] == 'procedure':
            if role != 'registers' or keys[i+1:i+1+len(SIGNATURE)] != SIGNATURE:
                fail('requires the unchanged HAL_GPIO_Init signature')
            headers += 1
            continue
        if keys[i-1] not in ('begin',';','then','else','do') or len(seen) >= len(expected):
            fail('requires the six proven direct HAL_GPIO_Init calls')
        name = expected[len(seen)]
        actual = ['(',*(['@'] if name != 'gpiog' else []),name,',','@',parameter,')',';']
        if keys[i+1:i+1+len(actual)] != actual:
            fail(f'requires the proven HAL_GPIO_Init call for {name}')
        if name == 'gpiog':
            port_g = i+2
        else:
            aliases.add(i+3)
        seen.append(name)
    if tuple(seen) != expected or headers != (2 if role == 'registers' else 0):
        fail('requires the six proven direct HAL_GPIO_Init calls and both headers')
    if {i for i,key in enumerate(keys) if key in GPIO_ALIASES} != aliases:
        fail('contains an unauthorized direct access or escaped GPIO/SYSCFG address')
    return port_g


def verify_project(inputs, source_texts, applied, target):
    selected = next((row for row in applied if row['id'] == FIX),None)
    if selected is None:
        return {}
    if target != TARGET:
        fail(f'requires {TARGET}')

    from .frontend import tokenize
    driver, = selected['requirements']
    roles = {selected['source']:'registers',driver:'caller'}
    for path,text in zip(inputs,source_texts):
        keys = [token.text.lower() for token in tokenize(text,str(path)) if token.kind not in ('comment','space')]
        role = roles.get(str(path))
        if role:
            owner = 'hal_stm32f7xx' if role == 'registers' else 'hal_ethernet'
            if keys[:3] != ['unit',owner,';'] or 'implementation' not in keys:
                fail(f'requires the proven {owner} module')
            bindings = declarations(keys) if role == 'registers' else ()
            callers(keys,role,bindings)
        elif not (GPIO_ALIASES | {'hal_gpio_init'}).isdisjoint(keys):
            fail(f'cannot authorize GPIO/SYSCFG overlays or HAL_GPIO_Init outside the proven call sites in {path}')
    return roles


def lower(tokens, role, target):
    if role is None:
        return [], set()
    if role not in ('registers','caller') or target != TARGET:
        fail(f'requires {TARGET} and an authorized GPIO module')
    keys = [token.text.lower() for token in tokens]
    owner = 'hal_stm32f7xx' if role == 'registers' else 'hal_ethernet'
    if keys[:3] != ['unit',owner,';'] or 'implementation' not in keys:
        fail(f'requires the proven {owner} module')
    bindings = declarations(keys) if role == 'registers' else ()
    port_g = callers(keys,role,bindings)
    edits, allowed = [], set()
    if bindings:
        guard = ('{$if SizeOf(TGPIO_TypeDef) <> 40}{$error FIX001: Unexpected GPIO layout}{$endif}'
                 '{$if SizeOf(TGPIO_InitTypeDef) <> 20}{$error FIX001: Unexpected GPIO init layout}{$endif} ')
        anchor = tokens[bindings[0][0]].start
        edits.append((anchor,anchor,guard))
    for first,last,address,keep in bindings:
        if keep:
            edits.append((tokens[first+3].start,tokens[last-1].end,f' absolute ${address:08X};'))
        else:
            edits.append((tokens[first].start,tokens[last-1].end,''))
        allowed.update(token.start for token in tokens[first+3:last])
    if port_g is not None:
        token = tokens[port_g]
        edits.append((token.start,token.end,'@mmGPIOG'))
    return edits, allowed
