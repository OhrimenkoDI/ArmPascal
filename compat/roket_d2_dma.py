"""Bind all RoketPas UART and I2C1/2 DMA buffers to the D2 linker section."""

from .h743_legacy_dmamux import verified_digest
from .ram_sections import REGIONS


FIX = 'roket-d2-dma-buffers'
TARGET, ORIGIN, WINDOW = REGIONS['d2']
BUFFER_SIZE = 2048
REGISTERS = {
    'usart1':('dma2_s2m0ar','dma2_s7m0ar'),
    'usart2':('dma1_s5m0ar','dma1_s6m0ar'),
    'usart3':('dma1_s1m0ar','dma1_s3m0ar'),
    'usart6':('dma2_s0m0ar','dma2_s1m0ar'),
    'uart4':('dma2_s3m0ar','dma2_s4m0ar'),
    'uart7':('dma2_s5m0ar','dma2_s6m0ar'),
    'i2c1':('dma1_s0m0ar','dma1_s4m0ar'),
    'i2c2':('dma1_s2m0ar','dma1_s7m0ar'),
}
OLD_ADDRESSES = {f'{port}dma{direction}bufaddr':f'u{port}dma'
                 for port in REGISTERS for direction in ('rx','tx')}


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs, sources):
    from .frontend import tokenize

    if len(inputs)!=len(sources):
        fail('requires matching inputs and sources')
    owners, digests = {}, {}
    for port in REGISTERS:
        module = f'u{port}dma'
        paths = [(path, source) for path, source in zip(inputs, sources) if path.stem.casefold()==module]
        digest = verified_digest(*paths[0]) if len(paths)==1 else None
        if not digest:
            fail(f'requires the pinned {module} source')
        owners[module] = str(paths[0][0])
        digests[module] = digest
    for path, source in zip(inputs,sources):
        module = path.stem.casefold()
        for token in tokenize(source,str(path)):
            key = token.text.casefold()
            if token.kind=='id' and key in OLD_ADDRESSES and module!=OLD_ADDRESSES[key]:
                fail(f'cannot relocate {token.text} referenced from {path.name}')
            if token.kind in ('hex','number'):
                if token.kind=='number':
                    value = int(key)
                else:
                    value = int(key[1:] if key.startswith('$') else key[2:],16)
                if ORIGIN<=value<ORIGIN+WINDOW and module not in owners:
                    fail(f'cannot combine relocated buffers with the fixed D2 address in {path.name}')
    return {'id':FIX,'stage':'frontend','version':1,'modules':owners,
            'sha256':digests,
            'behavior':'Allocate all sixteen UART and I2C1/2 buffers in linker-managed D2 SRAM'}


def buffer_edits(tokens, port):
    keys = [token.text.casefold() for token in tokens]
    edits, declarations = [],[]
    claimed_literals = set()
    for direction, register in zip(('rx','tx'),REGISTERS[port]):
        old = f'{port}dma{direction}bufaddr'
        storage = f'{port.upper()}DMA{direction.upper()}Storage'
        declarations.append(f"  {storage}: array[0..{BUFFER_SIZE-1}] of Byte; section '.apc.sram_d2';")
        if port.startswith('i2c'):
            view = f'{port}dma{direction}buf'
            cursor = f'{port}rxsrc' if direction=='rx' else f'{port}txdst'
        elif direction=='rx':
            view,cursor = f'{port}resivebuf',None
        else:
            view,cursor = None,'ptxdst' if port=='usart3' else f'{port}txdst'

        references = 0
        definitions = 0
        for i,key in enumerate(keys):
            if key!=old:
                continue
            if (keys[i+1:i+2]==['='] and tokens[i+2].kind=='hex' and keys[i+3:i+4]==[';']):
                raw = keys[i+2]
                address = int(raw[1:] if raw.startswith('$') else raw[2:],16)
                if address%32 or not ORIGIN<=address<=ORIGIN+WINDOW-BUFFER_SIZE:
                    fail(f'{old} lies outside the verified D2 SRAM window')
                definitions += 1
                claimed_literals.add(i+2)
                edits.append((tokens[i].start,tokens[i+3].end,''))
                continue
            if i<2 or keys[i-1]!=':=':
                fail(f'unhandled reference to {old}')
            destination = keys[i-2]
            end = i
            if destination==register:
                replacement = f'System.PtrUInt(@{storage}[0])'
            elif destination==view:
                replacement = f'@{storage}'
            elif direction=='tx' and destination==port+'txsrc' and not port.startswith('i2c'):
                # A byte pointer into the relocated array. Do not apply a byte
                # displacement to typed elements, MMIO destinations or views.
                declaration = [destination,':','^','byte',';']
                if (sum(keys[j:j+5]==declaration for j in range(len(keys)))!=1
                        or keys[i+1:i+2]!=['+'] or keys[i+3:i+4]!=[';']
                        or tokens[i+2].kind!='number' or not keys[i+2].isascii()
                        or not keys[i+2].isdecimal() or len(keys[i+2])>4):
                    fail(f'expected a constant byte offset into {old}')
                offset = int(keys[i+2])
                if offset>=BUFFER_SIZE:
                    fail(f'byte offset outside {old}')
                replacement = f'@{storage}[{offset}]'
                end = i+2
            elif destination==cursor:
                offset = '0'
                if port.startswith('i2c') and direction=='tx' and keys[i+1:i+3]==['+','offset']:
                    offset,end = tokens[i+2].text,i+2
                replacement = f'@{storage}[{offset}]'
            else:
                fail(f'cannot bind {old} to {destination}')
            if keys[end+1:end+2]!=[';']:
                fail(f'unhandled address expression involving {old}')
            references += 1
            edits.append((tokens[i].start,tokens[end].end,replacement))
        if definitions!=1 or references<2:
            fail(f'incomplete buffer binding for {port} {direction}')

    for i,token in enumerate(tokens):
        if i in claimed_literals or token.kind not in ('hex','number'):
            continue
        key = keys[i]
        value = int(key) if token.kind=='number' else int(key[1:] if key.startswith('$') else key[2:],16)
        if ORIGIN<=value<ORIGIN+WINDOW:
            fail(f'untracked D2 literal {token.text} in {port}')

    boundary = keys.index('implementation')
    opening = tokens[boundary].end
    edits.append((opening,opening,'\nvar\n'+'\n'.join(declarations)+'\n'))
    return edits


def apply_project(prepared, inputs, applied, target):
    selected = next((entry for entry in applied if entry['id']==FIX),None)
    if selected is None:
        return prepared
    if target!=TARGET:
        fail(f'requires {TARGET}')
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    updated = prepared.copy()
    for index,path in enumerate(inputs):
        module = path.stem.casefold()
        if selected['modules'].get(module)!=str(path):
            continue
        source,mapping = prepared[index]
        tokens = [token for token in tokenize(source,str(path)) if token.kind not in ('comment','space','directive')]
        updated[index] = replace_mapped_text(mapping,buffer_edits(tokens,module[1:-3]))
    return updated
