"""Remove only the unreachable LoadPG tail from a pinned GOZ source."""

import hashlib
import re

from .frontend import tokenize


FIX = 'goz-shuttle-load-pg-exit'
SOURCE_SHA256 = '2bd2b97ba9ddc19061c6777ec5597a71a9f6807c241e038b37fc9da13bff34ce'
G2T_FIX = 'goz-g2t-load-pg-exit'
G2T_SOURCE_SHA256 = 'cac7dd77871bad18451bb0ded13180812ccefa2d223b6b099b178425f0e4e4ac'
SIGNATURE = 'procedure loadpg ( dval : word ) ;'.split()
PROLOGUE = SIGNATURE + 'var i : integer ; begin exit ;'.split()
NEXT_HEADER = 'procedure commandinit ( ) ;'.split()


def routine_bounds(source, *, fix=FIX):
    tokens = [token for token in tokenize(source) if token.kind not in ('comment', 'space')]
    keys = [token.text.lower() for token in tokens]
    starts = [i for i in range(len(keys)) if keys[i:i + len(SIGNATURE)] == SIGNATURE]
    if len(starts) != 2 or 'implementation' not in keys[starts[0]:starts[-1]]:
        raise ValueError(f'FIX001: {fix} requires the original LoadPG interface and implementation')
    start = starts[1]
    if keys[start:start + len(PROLOGUE)] != PROLOGUE:
        raise ValueError(f'FIX001: {fix} requires an unconditional Exit as the first LoadPG statement')
    depth = 1
    stop = next((i for i in range(start + len(PROLOGUE), len(keys))
                 if keys[i:i + len(NEXT_HEADER)] == NEXT_HEADER), None)
    if stop is None or keys[stop - 2:stop] != ['end', ';']:
        raise ValueError(f'FIX001: {fix} could not find the original LoadPG end')
    for key in keys[start + len(PROLOGUE):stop - 2]:
        if key in ('begin', 'case'):
            depth += 1
        elif key == 'end':
            depth -= 1
        if depth <= 0 or key in ('procedure', 'function', 'try', 'asm'):
            raise ValueError(f'FIX001: {fix} found an unexpected LoadPG block')
    if depth != 1 or re.search(r'\{\s*\$|\(\*\s*\$', source[tokens[start].start:tokens[stop - 1].end]):
        raise ValueError(f'FIX001: {fix} found an unbalanced or conditional LoadPG')
    return tokens[start].start, tokens[start + len(PROLOGUE) - 1].end, tokens[stop - 2].start


def plan(inputs, source_texts, edits, applied, *, fix=FIX):
    source_sha256 = {FIX: SOURCE_SHA256, G2T_FIX: G2T_SOURCE_SHA256}[fix]
    matches = [(path, source) for path, source in zip(inputs, source_texts)
               if hashlib.sha256(path.read_bytes()).hexdigest() == source_sha256]
    if len(matches) != 1:
        raise ValueError(f'FIX001: {fix} requires one unchanged uTranslate source, SHA-256 {source_sha256}')
    path, source = matches[0]
    if path.read_bytes().decode('cp1251') != source:
        raise ValueError(f'FIX001: Source changed while planning {fix}')
    _, first, end = routine_bounds(source, fix=fix)
    replacement = re.sub(r'[^\r\n]', ' ', source[first:end])
    edits.setdefault(path, []).append((first, end, replacement))
    applied.append({'id': fix, 'version': 1, 'source': str(path), 'sha256': source_sha256,
                    'stage': 'before-preprocess',
                    'behavior': 'Keep the original LoadPG call and unconditional Exit; omit its unreachable tail'})
