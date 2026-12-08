"""Bind adjacent M0AR/NDTR assignments to directly declared static Char buffers."""
from .callback_project import Module
from .capacities import CapacityConstants
from .chararrays import char_arrays
from .ram_scopes import ScalarScopes


LIBRARY = 'dma-buffers-f401'
ADDRESS = {f'dma2_s{stream}m0ar': stream for stream in (5, 7)}
COUNT = {f'dma2_s{stream}ndtr': stream for stream in (5, 7)}
HELPERS = {'apcprogramdma2buffer', 'apccheckdma2copycount', 'apcstartdma2buffer', 'apccopydma2buffer'}
OWNED = set(ADDRESS) | set(COUNT) | HELPERS
END = {';', 'end', 'else', 'until'}


def lower_dma_buffers(tokens, path, libraries):
    if LIBRARY not in libraries:
        return [], set()
    from .frontend import CompatibilityError

    keys = [t.text.lower() for t in tokens]

    def fail(index, message):
        raise CompatibilityError(path, tokens[index], 'MP031', message)

    for i, key in enumerate(keys):
        if key in HELPERS:
            fail(i, 'DMA buffer helpers are reserved for validated source lowering')
    bindings = [i for i, key in enumerate(keys) if key in ADDRESS]
    if not bindings:
        for i, key in enumerate(keys):
            if key in COUNT and keys[i+1:i+2] == [':=']:
                fail(i, 'DMA NDTR writes require an adjacent M0AR buffer binding')
        return [], set()

    module = Module(tokens, path)
    scopes = ScalarScopes(module, {'dword': 'count', 'longword': 'count', 'byte': 'index', 'word': 'index'}, fail)
    for name in ('system', 'dword', 'longword'):
        if name in scopes.names:
            fail(scopes.names[name][0].declaration, 'DMA buffer operations require unshadowed System and count types')
    arrays = char_arrays(tokens)
    constants = CapacityConstants(tokens)
    edits, covered = [], set()
    aligned_buffers = set()

    def binding(index):
        candidates = scopes.names.get(keys[index], [])
        scope = scopes.owners[index]
        local = [item for item in candidates if scope and item.scope == scope]
        visible = local or [item for item in candidates if item.scope == 0]
        if len(visible) != 1 or visible[0].declaration >= index:
            return None
        return visible[0]

    def colon_after(index):
        i = index+1
        while keys[i:i+1] == [','] and i+1 < len(tokens) and tokens[i+1].kind == 'id':
            i += 2
        return i if keys[i:i+1] == [':'] else -1

    for i in bindings:
        stream = ADDRESS[keys[i]]
        counter = f'dma2_s{stream}ndtr'
        if (i == 0 or keys[i-1] not in {';', 'begin'} or len(keys) <= i+8
                or keys[i+1:i+3] != [':=', '@'] or tokens[i+3].kind != 'id'
                or keys[i+4:i+7] != [';', counter, ':='] or keys[i+8] not in END):
            fail(i, 'Expected consecutive whole-buffer M0AR and single-count NDTR assignments in one block')

        buffer = binding(i+3)
        if not buffer or buffer.storage != 'module':
            fail(i+3, 'DMA memory binding requires a directly declared module-level Char buffer')
        descriptor = arrays.get(colon_after(buffer.declaration)+1)
        if not descriptor or descriptor[0] is None or keys[descriptor[1]+1:descriptor[1]+2] != [';']:
            fail(i+3, 'DMA memory binding requires a directly declared module-level Char buffer')

        count_index = i+7
        count = tokens[count_index]
        count_code = '$'+count.text[2:] if keys[count_index].startswith('0x') else count.text
        declared_count = binding(count_index)
        if not declared_count or declared_count.kind != 'count':
            try:
                if count.kind in {'number', 'hex'}:
                    known = int(count_code[1:], 16) if count_code.startswith('$') else int(count_code)
                else:
                    known = constants.expression(count_index, count_index+1)
            except ValueError:
                fail(count_index, 'DMA count requires a literal, a local constant or directly declared DWord storage')
            if not 0 < known <= descriptor[0]+1:
                fail(count_index, 'DMA count is outside the static buffer capacity')

        address = '@'+tokens[i+3].text
        size = f'System.SizeOf({tokens[i+3].text})'
        if stream == 7:
            if declared_count and declared_count.kind == 'count' and declared_count.storage != 'value-parameter':
                fail(count_index, 'TX DMA count requires a by-value DWord parameter or constant shared by copy and transfer')
            # The guarded copy keeps the original DWord count until validation.
            copy = i-10
            if (copy < 1 or keys[copy-1] not in {';', 'begin'}
                    or keys[copy:i] != ['memcpy', '(', '@', keys[i+3], ',', keys[copy+5], ',', keys[count_index], ')', ';']):
                fail(i, 'TX DMA binding requires an adjacent memcpy to the same buffer with the same count')
            pointer = binding(copy+5)
            colon = colon_after(pointer.declaration) if pointer else -1
            if not pointer or pointer.storage != 'value-parameter' or keys[colon+1:colon+3] != ['^', 'byte']:
                fail(copy+5, 'TX DMA copy requires a directly declared byte-pointer value parameter')
            copy_name, count_argument = tokens[copy], tokens[copy+7]
            edits.append((copy_name.start, copy_name.end, 'APCCopyDMA2Buffer'))
            edits.append((count_argument.start, count_argument.start, size+', '))
            covered.add(copy_name.start)
            declaration = buffer.declaration
            end = descriptor[1] + 1
            if (declaration not in aligned_buffers and keys[declaration-1] in {'var', ';'}
                    and keys[declaration+1] == ':' and keys[end+1] not in
                    {'absolute', 'external', 'volatile', 'sfr', 'public', 'export', 'section', 'cvar', 'weakexternal'}):
                # FPC allocates a static variable after reading the token after its semicolon.
                first = tokens[declaration+1].end
                last = tokens[end+1].end
                edits.extend([(first, first, ' {$push}{$codealign varmin=4} '), (last, last, ' {$pop}')])
                aligned_buffers.add(declaration)

        # Preserve whitespace/comments and source coordinates between the
        # two original statements. The helper validates both before storing.
        edits.append((tokens[i].start, tokens[i+3].end, f'APCProgramDMA2Buffer({stream}, {address}, {size}, {count_code})'))
        edits.extend((tokens[j].start, tokens[j].end, '') for j in range(i+5, i+8))
        covered.update((tokens[i].start, tokens[i+5].start))

        # A start belongs to this pair only within the same straight-line
        # block. The legacy RX open path also zeros two scalar indices.
        j = i+9
        if keys[i+8] != ';':
            continue
        while keys[j+1:j+4] == [':=', '0', ';']:
            index = binding(j)
            if not index or index.kind != 'index' or index.storage not in {'module', 'local'}:
                break
            j += 4
        enable = f'en_dma2_s{stream}cr_bit'
        if keys[j:j+3] == [enable, ':=', '1'] and keys[j+3:j+4] and keys[j+3] in END:
            call = f'APCStartDMA2Buffer({stream}, {address}, {size}, {count_code})'
            edits.append((tokens[j].start, tokens[j+2].end, call))
            covered.add(tokens[j].start)

    for i, key in enumerate(keys):
        if key in COUNT and keys[i+1:i+2] == [':='] and tokens[i].start not in covered:
            fail(i, 'DMA NDTR writes require an adjacent M0AR buffer binding')
    return edits, covered
