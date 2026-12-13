"""Move checked fixed-address SD staging and recording buffers into AXI SRAM."""

from hashlib import sha256


FIX = 'roket-sd-idma-buffer'
EDF_FIX = 'roket-edf-log-buffer'
TARGET = 'STM32H743VI'
BUFFERS = {
    FIX: ('usdcard', ('98da367c5742a8c7c598080d752732d34792bb68bbe2df9b108d5df7da59f643',),
          'sd_idma_buf_addr', 'sdidmabuf', 5, 5),
    EDF_FIX: ('uedflog', (
                '9ce1674ab9bb9d8dc226afa9253b78b8dffe620e912cb59d5fc93f08c9f606d1',
                'cad1e45c62bbbb643cc3979502f41b0ab69c401e6693b34b64a16b89fcb280b4'),
              'edf_record_buffer_addr', 'edfrecordbuffers', 2, 5),
}


def fail(fix, reason):
    raise ValueError(f'FIX001: {fix} {reason}')


def pinned_source(inputs, sources, unit, digests, fix):
    # Check the bytes and the actual translation text before any edits.
    if len(inputs) != len(sources):
        fail(fix, 'requires matching input and source lists')
    owners = [(path, source) for path, source in zip(inputs, sources) if path.stem.casefold() == unit]
    if len(owners) != 1:
        fail(fix, f'requires the pinned {unit} source')
    path, source = owners[0]
    data = path.read_bytes()
    digest = sha256(data).hexdigest()
    if digest not in digests:
        fail(fix, f'requires the pinned {unit} source')
    encoding = 'utf-8-sig' if data.startswith(b'\xef\xbb\xbf') else 'cp1251'
    if data.decode(encoding) != source:
        fail(fix, f'translation input differs from the pinned {unit} source')
    return path, source, digest


def plan(inputs, sources, fix=FIX):
    from .frontend import tokenize

    unit, digests, address, _, _, _ = BUFFERS[fix]
    owner, _, digest = pinned_source(inputs, sources, unit, digests, fix)
    for path, source in zip(inputs, sources):
        if path != owner and any(token.kind == 'id' and token.text.casefold() == address
                                 for token in tokenize(source, str(path))):
            fail(fix, f'cannot replace a fixed buffer address referenced from {path.name}')
    return {'id': fix, 'stage': 'frontend', 'version': 1, 'source': str(owner), 'sha256': digest,
            'behavior': 'Allocate the selected buffer as a linker-owned aligned AXI object'}


def buffer_edits(tokens, fix=FIX):
    keys = [token.text.casefold() for token in tokens]
    rules = (
        ('sd_idma_buf_addr = 0x24000000 ;', '', 1),
        ('sdidmabuf : ^ tsdcardsector ;', "SDIDMAStorage: TSDCardSector; section '.apc.sram_axi';", 1),
        ('sdidmabuf := sd_idma_buf_addr ;', '', 1),
        ('sdidmabuf ^ [', 'SDIDMAStorage[', 3),
        ('sdmmc1_idmabase0r := sd_idma_buf_addr ;',
         'SDMMC1_IDMABASE0R := System.PtrUInt(@SDIDMAStorage);', 3),
    )
    if fix == EDF_FIX:
        rules = (
            ('edf_record_buffer_addr = 0x24000200 ;', '', 1),
            ('edfrecordbuffers : ^ tedfrecordbufferring ;',
             "EDFRecordStorage: TEDFRecordBufferRing; section '.apc.sram_axi';", 1),
            ('edfrecordbuffers := edf_record_buffer_addr ;', '', 1),
            ('edfrecordbuffers ^ [', 'EDFRecordStorage[', 3),
        )
    _, _, address, pointer, address_count, pointer_count = BUFFERS[fix]
    if keys.count(address) != address_count or keys.count(pointer) != pointer_count:
        fail(fix, 'unexpected buffer address or pointer references')
    edits = []
    for pattern, replacement, expected in rules:
        wanted = pattern.split()
        positions = [i for i in range(len(keys)) if keys[i:i+len(wanted)] == wanted]
        if len(positions) != expected:
            fail(fix, f'expected {expected} occurrence(s) of {pattern}')
        edits.extend((tokens[i].start, tokens[i+len(wanted)-1].end, replacement) for i in positions)
    return edits


def apply_project(prepared, inputs, applied, target):
    selected = [entry for entry in applied if entry['id'] in BUFFERS]
    if not selected:
        return prepared
    if target != TARGET:
        fail(selected[0]['id'], f'requires {TARGET}')
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    updated = prepared.copy()
    for entry in selected:
        index = next(i for i, path in enumerate(inputs) if str(path) == entry['source'])
        source, mapping = updated[index]
        tokens = [token for token in tokenize(source, entry['source']) if token.kind not in ('comment', 'space')]
        updated[index] = replace_mapped_text(mapping, buffer_edits(tokens, entry['id']))
    return updated
