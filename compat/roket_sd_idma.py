"""Replace the pinned uSDCard staging address with linker-owned AXI storage."""

from hashlib import sha256


FIX = 'roket-sd-idma-buffer'
TARGET = 'STM32H743VI'
UNIT = 'usdcard'
DIGEST = '98da367c5742a8c7c598080d752732d34792bb68bbe2df9b108d5df7da59f643'


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs, sources):
    from .frontend import tokenize

    owners = [path for path in inputs if path.stem.casefold() == UNIT]
    if len(owners) != 1 or sha256(owners[0].read_bytes()).hexdigest() != DIGEST:
        fail('requires the pinned uSDCard source')
    owner, = owners
    for path, source in zip(inputs, sources):
        if path != owner and any(token.kind == 'id' and token.text.casefold() == 'sd_idma_buf_addr'
                                 for token in tokenize(source, str(path))):
            fail(f'cannot replace a staging address referenced from {path.name}')
    return {'id': FIX, 'stage': 'frontend', 'version': 1, 'source': str(owner), 'sha256': DIGEST,
            'behavior': 'Use a linker-owned aligned AXI sector for SDMMC1 IDMA and Pascal accesses'}


def buffer_edits(tokens):
    keys = [token.text.casefold() for token in tokens]
    rules = (
        ('sd_idma_buf_addr = 0x24000000 ;', '', 1),
        ('sdidmabuf : ^ tsdcardsector ;', "SDIDMAStorage: TSDCardSector; section '.apc.sram_axi';", 1),
        ('sdidmabuf := sd_idma_buf_addr ;', '', 1),
        ('sdidmabuf ^ [', 'SDIDMAStorage[', 3),
        ('sdmmc1_idmabase0r := sd_idma_buf_addr ;',
         'SDMMC1_IDMABASE0R := System.PtrUInt(@SDIDMAStorage);', 3),
    )
    if keys.count('sd_idma_buf_addr') != 5 or keys.count('sdidmabuf') != 5:
        fail('unexpected staging address or pointer references')
    edits = []
    for pattern, replacement, expected in rules:
        wanted = pattern.split()
        positions = [i for i in range(len(keys)) if keys[i:i+len(wanted)] == wanted]
        if len(positions) != expected:
            fail(f'expected {expected} occurrence(s) of {pattern}')
        edits.extend((tokens[i].start, tokens[i+len(wanted)-1].end, replacement) for i in positions)
    return edits


def apply_project(prepared, inputs, applied, target):
    selected = next((entry for entry in applied if entry['id'] == FIX), None)
    if selected is None:
        return prepared
    if target != TARGET:
        fail(f'requires {TARGET}')
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    index = next(i for i, path in enumerate(inputs) if str(path) == selected['source'])
    source, mapping = prepared[index]
    tokens = [token for token in tokenize(source, selected['source']) if token.kind not in ('comment', 'space')]
    updated = prepared.copy()
    updated[index] = replace_mapped_text(mapping, buffer_edits(tokens))
    return updated
