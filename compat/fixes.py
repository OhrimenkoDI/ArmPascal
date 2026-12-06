"""Explicit, version-pinned source fixes; never edit imported source files.

Each fix is a set of insertions into the original token stream. The frontend
includes these in its normal source map. An exact raw-byte SHA is mandatory.
"""
import hashlib
from .frontend import tokenize

CRC_SHA256 = '4d219c1d02822d1e5ffef06512ebca3191cfd521e621c1119c58a729cee558df'
FIX_NAMES = ('crc32-bounds',)


def plan_fixes(inputs, source_texts, requested):
    requested = tuple(requested)
    if len(set(requested)) != len(requested):
        raise ValueError('FIX001: Duplicate source fix')
    if set(requested)-set(FIX_NAMES):
        raise ValueError('FIX001: Unknown source fix')
    edits, applied = {}, []
    if 'crc32-bounds' in requested:
        matches = [(path,text) for path,text in zip(inputs,source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == CRC_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: crc32-bounds requires exactly one unchanged uCRC32 source, SHA-256 '+CRC_SHA256)
        path,source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning crc32-bounds')
        tokens = [t for t in tokenize(source,str(path)) if t.kind not in ('space','comment')]
        keys = [t.text.lower() for t in tokens]
        impl = keys.index('implementation')
        routine = next(i for i in range(impl,len(keys)-1)
                       if keys[i:i+2] == ['procedure','calccrc32st'])
        body = next(i for i in range(routine,len(keys)) if keys[i]=='begin')
        loop = next(i for i in range(body,len(keys)) if keys[i]=='for')
        # Only this exact version is eligible; assertions detect mistakes in the recipe.
        assert keys[loop:loop+8] == ['for','i',':=','0','to','count','-','1']
        guard = (' if System.Length(crc32st) < 9 then System.Halt(201);'
                 ' if NeedTestCRC32 and (count > System.Length(stin)) then System.Halt(201); ')
        edits[path] = [(tokens[body].end,tokens[body].end,guard),
                       (tokens[loop].start,tokens[loop].start,'if count <> 0 then ')]
        applied.append({'id':'crc32-bounds','version':1,'source':str(path),'sha256':CRC_SHA256,
                        'behavior':'Empty enabled CRC is 00000000; count cannot exceed input storage; output requires 9 bytes'})
    return edits,applied
