"""Migrate verified H743 source aliases away from reserved RCC_AHB1ENR bit 2."""

from hashlib import sha256

FIX = 'h743-legacy-dmamux-clock'
LIBRARY = 'clock-registers-h7'
REVISIONS = {
    'uusart2dma': ('8feefa85f6ca3104463bea540e26d6ea79c7f823cd0c0891266c4577cfc276ef', 'usart2', 1),
    'uusart3dma': ('38a1b55f98ddfaf0d5b36334aae88d7d61c45bbc3f50ac3bd05457566e6f1f11', '', 1),
    'uusart6dma': ('caf3991a5f90e6fd0133f0c0c0b4375f6fdc131b0c8d332345b554f48532b62c', 'usart6', 2),
    'uusart1dma': ('5ad26706d72961010340514b619decef8de2963b19a077d418bed4577a1f219b', 'usart1', 2),
    'uuart4dma': ('d5cf3b1fa6371224c0f7b5541cc5a133ad8ce6445abcdfe1f1ec8ebdbf11ac49', 'uart4', 2),
    'uuart7dma': ('c0d8a0c79cce65f77f60dd0184c1c915c23f5000d5333b410873e8d822326ad8', 'uart7', 2),
    'ui2c1dma': ('f5da568d03392fa8c39751e110d23f9b0776e754b927b9c309ded74ffcd73b2f', 'i2c1', 1),
    'ui2c2dma': ('ee882219620fec9e2a5f7c7d9076b30f3c25cec7dee1f47fce63930e93ed4b71', 'i2c2', 1),
}


# Additional audited inputs. Keep each digest associated with its module.
ADDITIONAL = {
    'uuart4dma': 'e3e9fe82ea11d22feec9118df2902e8f394d4641151ef2a1671852dfcc080623',
    'uuart7dma': '52edd39ad644e15ab139772fe5f1d215edaa91f3ed405a1c183e8532e31bf18f',
}


def verified_digest(path, source):
    name = path.stem.casefold()
    data = path.read_bytes()
    digest = sha256(data).hexdigest()
    if digest in (REVISIONS[name][0], ADDITIONAL.get(name)):
        return digest if data.decode("cp1251") == source else None
    return None


def verify(fixes, target, libraries):
    if FIX in fixes and (target != 'STM32H743VI' or LIBRARY not in libraries):
        raise ValueError(f'FIX001: {FIX} requires STM32H743VI and --library {LIBRARY}')


def plan(inputs, texts, edits, applied):
    from .frontend import tokenize

    if len(inputs)!=len(texts):
        raise ValueError(f'FIX001: {FIX} requires matching inputs and sources')
    matches = [(path, source) for path, source in zip(inputs, texts) if path.stem.casefold() in REVISIONS]
    if not matches:
        raise ValueError(f'FIX001: {FIX} requires a verified H743 DMA source')
    for path, source in matches:
        name = path.stem.casefold()
        original, alias_prefix, controller = REVISIONS[name]
        digest = verified_digest(path, source)
        if not digest:
            expected = ' or '.join(filter(None, (original, ADDITIONAL.get(name))))
            raise ValueError(f'FIX001: {FIX} requires the original {path.name}, SHA-256 {expected}')
        alias = alias_prefix + 'dmamux1en_rcc_ahb1enr_bit'
        tokens = [token for token in tokenize(source, str(path)) if token.kind not in ('space','comment')]
        keys = [token.text.casefold() for token in tokens]
        uses = [i for i, key in enumerate(keys) if key==alias]
        if len(uses)!=2:
            raise ValueError(f'FIX001: {FIX} requires exactly one declaration and write of {alias}')
        declaration, assignment = uses
        clock = f'dma{controller}en_bit'
        if (keys[declaration-1:declaration+9] != ['var',alias,':','sbit','at','rcc_ahb1enr','.','b2',';','var']
                or keys[assignment:assignment+4]!=[alias,':=','1',';']
                or not any(keys[i:i+4]==[clock,':=','1',';'] for i in range(assignment-60,assignment))):
            raise ValueError(f'FIX001: {FIX} requires a DMA enable immediately before the legacy {alias} write')
        start, end = tokens[declaration-1].start, tokens[declaration+7].end
        blank = ''.join(char if char in '\r\n' else ' ' for char in source[start:end])
        first, stop = tokens[assignment].start, tokens[assignment+3].end
        repeat = f'while DMA{controller}EN_bit=0 do Nop;'
        if len(repeat)>stop-first or '\n' in source[first:stop]:
            raise ValueError(f'FIX001: {FIX} cannot preserve source coordinates for {path.name}')
        edits.setdefault(path,[]).extend(((start,end,blank),(first,stop,repeat.ljust(stop-first))))
        applied.append({'id':FIX,'version':1,'stage':'before-preprocess','source':str(path),
                        'sha256':digest,'behavior':f'Use DMA{controller} clock readback instead of reserved bit 2'})
