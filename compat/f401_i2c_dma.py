"""F401 I2C1 TX. Prove a private ^Byte/Byte binding before writing DMA1."""
from .targets import get_target


def checked_tx(scopes, i, target, fail):
    """Match one PAR/M0AR/NDTR group and every call to its private procedure."""
    module = scopes.module
    keys, tokens = module.keys, module.tokens
    owner = scopes.owners[i]
    if (owner not in scopes.bodies or keys[owner-1] != 'procedure' or module.public(owner)
            or len(scopes.names.get(keys[owner], ())) != 1):
        fail(i, 'DMA1 byte binding requires a private non-overloaded procedure')
    body, end = scopes.bodies[owner]
    if (i+7 >= len(keys) or keys[i-6] not in ('begin',';') or keys[i+1] != ':=' or keys[i+3:i+6] != [';', 'dma1_s7ndtr', ':=']
            or keys[i+7:i+8] not in ([';'], ['end'])):
        fail(i, 'Expected consecutive I2C1 PAR, M0AR and same-stream NDTR statements')
    # Only ordinary single-name value parameters. The last two must be ^Byte, Byte.
    p, n = i+2, i+6
    pos = owner+2
    prefix = 0
    while keys[pos+1:pos+4] in ([':', 'word', ';'], [':', 'byte', ';']):
        if tokens[pos].kind != 'id':
            fail(pos, 'Expected a direct value parameter')
        prefix += 1
        pos += 4
    if (keys[owner+1] != '(' or keys[pos:pos+10] !=
            [keys[p], ':', '^', 'byte', ';', keys[n], ':', 'byte', ')', ';']
            or keys[p] == keys[n] or any(keys[j] in ('byte','word') for j in module.declarations)
            or module.imports or 'with' in keys or 'asm' in keys):
        fail(i, 'Expected direct ^Byte and Byte value parameters with unambiguous types')
    for index, decl in ((p,pos), (n,pos+5)):
        matches = [item for item in scopes.names.get(keys[index], ()) if item.scope == owner]
        if len(matches) != 1 or matches[0].storage != 'value-parameter' or matches[0].declaration != decl:
            fail(index, 'Ambiguous DMA1 parameter')
        for use in range(owner+1, end):
            if keys[use] != keys[index] or use in (index,decl):
                continue
            if index == n and keys[use-1] == ':=' and keys[use+1] == ';':
                continue  # Reading the count into another value is harmless.
            fail(use, 'DMA1 parameter may be changed or escape before binding')

    def number(j):
        negative = keys[j:j+1] == ['-']
        j += int(negative)
        if (j >= len(keys) or tokens[j].kind != 'number' or len(keys[j]) > 5
                or not keys[j].isascii() or not keys[j].isdecimal()):
            fail(min(j,len(keys)-1), 'DMA1 byte bounds and count require decimal literals')
        return (-1 if negative else 1)*int(keys[j]), j+1

    binding = None
    for call, name in enumerate(keys):
        if name != keys[owner] or call == owner:
            continue
        if (call <= end or keys[call-1] not in ('begin',';','then','else','do','repeat')
                or keys[call+1:call+2] != ['(']):
            fail(call, 'Indirect, recursive or exported DMA1 procedure reference')
        j = call+2
        for _ in range(prefix):
            if j+1 >= len(keys) or tokens[j].kind not in ('id','number','hex') or keys[j+1] != ',':
                fail(call, 'DMA1 prefix arguments require direct scalars')
            j += 2
        if keys[j:j+1] != ['@'] or keys[j+2:j+3] != ['[']:
            fail(call, 'DMA1 TX requires a module Byte array element address')
        array = keys[j+1]
        objects = scopes.names.get(array, ())
        if len(objects) != 1 or objects[0].storage != 'module' or objects[0].declaration >= owner:
            fail(j+1, 'DMA1 TX buffer must be a unique unshadowed module variable')
        decl = objects[0].declaration
        if keys[decl+1:decl+4] != [':','array','[']:
            fail(decl, 'DMA1 TX requires a directly declared Byte array')
        low, k = number(decl+4)
        if keys[k:k+1] != ['..']:
            fail(decl, 'Unverified DMA1 array lower bound')
        high, k = number(k+1)
        if keys[k:k+4] != [']','of','byte',';'] or not 1 <= high-low+1 <= 65535:
            fail(decl, 'Expected static Byte array storage without placement directives')
        index, k = number(j+3)
        if keys[k:k+2] != [']',',']:
            fail(call, 'Expected one static element index followed by a count')
        count, k = number(k+2)
        if keys[k:k+1] != [')'] or not low <= index <= high or not 1 <= count <= min(255, high-index+1):
            fail(call, 'DMA1 TX count or element offset exceeds Byte array bounds')
        current = (tokens[decl].text, high-low+1, index, count)
        if binding and current != binding:
            fail(call, 'DMA1 TX call sites require the same verified buffer range')
        binding = current
    if not binding:
        fail(i, 'No verified direct call to DMA1 TX procedure')
    array, size, index, count = binding
    chip = get_target(target)
    ptr = f'System.PtrUInt({tokens[p].text})'
    length = tokens[n].text
    base = 'MikroDMA1ConfigF401.APCDMA1Streams[7]'
    # EN=0, CHSEL=1, DIR=01, MINC=1, byte widths, single transfers,
    # no circular/double-buffer mode. Ignore priority, IRQ enables and reserved bits.
    guard = (f'if (MikroCompat.__APCVolatileLoad32(@{base}.CR) and $0FECFFE1) <> $02000440 '
             'then System.Halt(215); ')
    def store(field, value):
        return f'MikroCompat.__APCVolatileStore32(@{base}.{field}, {value})'
    return (f'begin if (System.SizeOf({array}) <> {size}) or ({ptr} <> System.PtrUInt(@{array}[{index}])) '
            f'or ({length} <> {count}) or ({ptr} < ${chip.ram_base:X}) or ({ptr} > ${chip.stack_top-count:X}) '
            f'then System.Halt(216); {guard}{store("PAR", "$40005410")}; '
            f'{guard}{store("M0AR", ptr)}; {guard}{store("NDTR", length)} end')
