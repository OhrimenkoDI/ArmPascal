"""Bind the DMA1 and DMA2 clock gates without accessing reserved bits."""

DMA_CLOCKS = {'dma1en_bit': 1, 'dma2en_bit': 2}
OWNED = frozenset(DMA_CLOCKS) | {'apch7readdmaclock', 'apch7writedmaclock'}


def lower_dma_clocks(tokens, path):
    from .frontend import CompatibilityError

    keys = [token.text.casefold() for token in tokens]
    edits = []
    for i, key in enumerate(keys):
        if key not in DMA_CLOCKS:
            continue
        token = tokens[i]
        controller = DMA_CLOCKS[key]
        before = keys[i-1] if i else ''
        after = keys[i+1:i+2]
        if (after == [':='] and before in ('begin',';','then','else','do','repeat',':')
                and keys[i+2:i+3] in (['0'],['1']) and keys[i+3:i+4] in ([';'],['end'],['else'])):
            end = tokens[i+2].end
            edits.append((token.start, end, f'APCH7WriteDMAClock({controller},{keys[i+2]})'))
        elif (before in ('(', 'while', 'if', 'until', 'and', 'or')
              and after in (['='],['<>']) and keys[i+2:i+3] in (['0'],['1'])
              and keys[i+3:i+4] in ([')'],['then'],['do'],['and'],['or'],[';'],['end'])):
            edits.append((token.start,token.end,f'APCH7ReadDMAClock({controller})'))
        else:
            raise CompatibilityError(path,token,'MP024','H7 DMA clock aliases require a literal write or comparison with 0 or 1')
    return edits
