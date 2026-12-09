"""Version-pinned address binding for F767 Ethernet register records."""
import hashlib


FIX = 'goz-window-ether-mmio'
SHUTTLE_FIX = 'goz-shuttle-ether-mmio'
G2T_FIX = 'goz-g2t-ether-mmio'
AERO_FIX = 'aero15t-ether-mmio'
G2T_DRIVER = 'g2t-driver'
TARGET = 'STM32F767ZI'
BASE = 0x40028000
SIZE = 0x1058
LAYOUT_SHA256 = '95e9eb7d33420a61968e02c8df613b13c871c6b395d0f5a48699c796bed1b488'
REGISTER_DECLARATION = 'mmeth : teth_typedef ; absolute eth ; volatile ; sfr ; far ;'.split()
INSTANCE_ASSIGNMENT = 'peth ^ . instance := @ mmeth ;'.split()
MODULES = {
    'hal_ethernet': 'fc1a98ded40db18096742ededd1b5c40ccb285c610e89b577ec0740edbd04319',
    'drv_ethernet': 'b970e9371e4f1deddb83876e46bde060b4b0d2a5f7d24b90792e5426cd456047',
    'hal_stm32f7xx': '73e9c2a117cfaf74a231ecead46694e882e5f136546b45c03eea8a463d013588',
}
SHUTTLE_MODULES = {**MODULES,
                   'drv_ethernet':'131af4982b50cb1d75fe7467e4b59c97e312eb0cf4a84e423068102c3b7584bb'}
G2T_MODULES = {**MODULES,
               'drv_ethernet':'1891759acbbed3728dfc75fea7090d45021fe0b1fd520486665d4fda3397de47'}
AERO_MODULES = {**MODULES,
                'drv_ethernet':'f37cd0620c5116b9c074e2ac5cdefab4b89cc34d750b395d2c9c7df2091a7ab5'}
FIX_MODULES = {FIX:MODULES, SHUTTLE_FIX:SHUTTLE_MODULES, G2T_FIX:G2T_MODULES, AERO_FIX:AERO_MODULES}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def pin_sources(inputs, source_texts, modules=MODULES, diagnostic=fail):
    expected = {digest:module for module,digest in modules.items()}
    matched = {}
    for path, text in zip(inputs, source_texts):
        raw = path.read_bytes()
        module = expected.get(hashlib.sha256(raw).hexdigest())
        if module is None:
            continue
        if module in matched or raw.decode('cp1251') != text:
            diagnostic(f'requires one unchanged source for {module}')
        matched[module] = str(path)
    if set(matched) != set(modules):
        missing = ', '.join(f'{name} (SHA-256 {digest})' for name,digest in modules.items() if name not in matched)
        diagnostic(f'requires unchanged sources: {missing}')
    return matched


def plan(inputs, source_texts, *, fix=FIX):
    expected = FIX_MODULES[fix]

    def diagnostic(message):
        raise ValueError(f'FIX001: {fix} {message}')

    modules = pin_sources(inputs, source_texts, expected, diagnostic)
    return {'id':fix,'version':1,'source':modules['hal_ethernet'],'sha256':expected['hal_ethernet'],
            'requirements':{modules[name]:digest for name,digest in expected.items() if name != 'hal_ethernet'},
            'behavior':'Preserve the Ethernet record address and disable CSE in the two Ethernet modules'}


def register_declaration(keys):
    positions = [i for i,key in enumerate(keys) if key == 'mmeth']
    if len(positions) != 1:
        fail('expects exactly one mmETH declaration in HAL_Ethernet')
    start, = positions
    end = start+len(REGISTER_DECLARATION)
    if keys[start:end] != REGISTER_DECLARATION:
        fail('requires mmETH:TETH_TypeDef; absolute ETH; volatile; sfr; far;')
    first = keys.index('teth_typedef') if 'teth_typedef' in keys else start
    last = next((i for i in range(first,start) if keys[i] == 'end'), start)
    layout = ' '.join(keys[first:last+1]).encode('utf-8')
    if hashlib.sha256(layout).hexdigest() != LAYOUT_SHA256:
        fail('requires the proven 0x1058-byte TETH_TypeDef register layout')
    return start, end


def verify_project(inputs, source_texts, applied, target):
    choices = [row for row in applied if row['id'] in FIX_MODULES]
    if not choices:
        return {}
    if target!=TARGET:
        fail(f'requires {TARGET}')
    if len(choices)!=1:
        fail('requires a single matching Ethernet source profile')
    selected, = choices
    expected = FIX_MODULES[selected['id']]

    from .frontend import tokenize
    roles = {selected['source']:'registers'}
    roles.update({path:'driver' if digest == expected['drv_ethernet'] else 'device'
                  for path,digest in selected['requirements'].items()})
    for path,text in zip(inputs,source_texts):
        role = roles.get(str(path))
        keys = [t.text.lower() for t in tokenize(text,str(path)) if t.kind not in ('comment','space')]
        positions = [i for i,key in enumerate(keys) if key == 'mmeth']
        if role == 'registers':
            if keys[:3] != ['unit','hal_ethernet',';']:
                fail('expected the HAL_Ethernet source')
            register_declaration(keys)
        elif role == 'driver':
            if (keys[:3] != ['unit','drv_ethernet',';'] or len(positions) != 1
                    or keys[positions[0]-6:positions[0]+2] != INSTANCE_ASSIGNMENT):
                fail('requires the sole Drv_Ethernet binding pEth^.Instance := @mmETH')
        elif positions:
            fail(f'mmETH references outside the proven binding are unsupported in {path}')
        if role == 'device':
            if keys[:3] != ['unit','hal_stm32f7xx',';']:
                fail('expected the HAL_STM32F7xx source')
            for definition in ('periph_base : dword = 0x40000000 ;',
                               'ahb1periph_base : dword = periph_base + 0x00020000 ;',
                               'eth : dword = ahb1periph_base + 0x8000 ;'):
                clause = definition.split()
                if sum(keys[i:i+len(clause)] == clause for i,key in enumerate(keys) if key == clause[0]) != 1:
                    fail('requires the proven ETH address $40028000')
    driver_role = G2T_DRIVER if selected['id']==G2T_FIX else 'driver'
    return {path:driver_role if role=='driver' else role for path,role in roles.items() if role!='device'}


def lower(tokens, role, target):
    if role is None:
        return [], set()
    if role not in ('registers','driver',G2T_DRIVER) or target != TARGET:
        fail(f'requires {TARGET} and an authorized Ethernet module')
    keys = [token.text.lower() for token in tokens]
    name = 'hal_ethernet' if role == 'registers' else 'drv_ethernet'
    if keys[:3] != ['unit',name,';'] or 'implementation' not in keys:
        fail(f'requires the interface and implementation of {name}')
    edits, allowed = [], set()
    if role == 'registers':
        start,end = register_declaration(keys)
        first,stop = tokens[start+3],tokens[end-1]
        guard = (f'{{$if SizeOf(TETH_TypeDef) <> {SIZE}}}'
                 '{$error FIX001: Unexpected F767 Ethernet register layout}{$endif} ')
        edits.append((tokens[start].start,tokens[start].start,guard))
        edits.append((first.start,stop.end,f' absolute ${BASE:08X};'))
        allowed.update(token.start for token in tokens[start+3:end])
    return edits, allowed
