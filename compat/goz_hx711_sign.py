"""Use scalar sign tests for the pinned GozStend HX711 readout."""

import hashlib


FIX = 'goz-direct-hx711-sign'
SOURCE_SHA256 = '12effd88b3f664492613873558e20b8fe7139a1e395dfb58aa84aad9c8cadc1c'
SIGN_BITS = {'1': 23, '2': 23, '3': 23, 'U': 24, 'I': 24}


def source_edits(source):
    edits = []
    for channel, bit in SIGN_BITS.items():
        sample, value = f'HX711ResTmp{channel}', f'HX711Res{channel}'
        sign = 1 << bit
        extension = -(sign << 1) & 0xFFFFFFFF
        before = (f'if {sample}.{bit}=1 then {value}:={sample} or 0x{extension:08X}'
                  f' else {value}:={sample};')
        after = f'{value}:={sample} or (-({sample} and ${sign:X}) and ${extension:08X});'
        assert source.count(before) == 1 and len(after) <= len(before), sample
        start = source.index(before)
        edits.append((start, start + len(before), after.ljust(len(before))))
    return edits


def apply(source):
    for start, end, replacement in source_edits(source):
        source = source[:start] + replacement + source[end:]
    return source


def plan(inputs, sources, applied):
    matches = []
    for path, source in zip(inputs, sources):
        if path.name.casefold() != 'uhx711.mpas':
            continue
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
            continue
        if raw.decode('cp1251') != source:
            raise ValueError(f'FIX001: Source changed while planning {FIX}')
        matches.append(path)
    if len(matches) != 1:
        raise ValueError(f'FIX001: {FIX} requires exactly one unchanged GozStend uHX711 source, '
                         f'SHA-256 {SOURCE_SHA256}')
    path = matches[0]
    applied.append({'id': FIX, 'version': 1, 'source': str(path), 'sha256': SOURCE_SHA256,
                    'stage': 'before-preprocess',
                    'behavior': 'Use five scalar sign masks with the existing 24/25-bit extension semantics'})
