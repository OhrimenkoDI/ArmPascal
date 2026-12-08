"""Explicit, version-pinned source fixes; never edit imported source files.

Each fix is a set of edits to the original token stream. The frontend
includes these in its normal source map. An exact raw-byte SHA is mandatory.
"""
import hashlib
from .frontend import tokenize

CRC_SHA256 = '4d219c1d02822d1e5ffef06512ebca3191cfd521e621c1119c58a729cee558df'
CRC16_AERO_SHA256 = '1a3757677a9c8922f48902a772402be20bb2000e3ecc5d213b5384a6da77c072'
GOZ_TIMING_SHA256 = '36c49ad9f5ef4394c0c96d9346b078353d27e8e9f9c6c8da1078ab6e8d038e40'
FIX_NAMES = ('crc32-bounds','crc16-word-count','goz-systick-reload')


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
    if 'crc16-word-count' in requested:
        matches=[(path,text) for path,text in zip(inputs,source_texts)
                 if hashlib.sha256(path.read_bytes()).hexdigest()==CRC16_AERO_SHA256]
        if len(matches)!=1:
            raise ValueError('FIX001: crc16-word-count requires exactly one unchanged Aero15t uCRC16 source, SHA-256 '+CRC16_AERO_SHA256)
        path,source=matches[0]
        if path.read_bytes().decode('cp1251')!=source:
            raise ValueError('FIX001: Source changed while planning crc16-word-count')
        tokens=[t for t in tokenize(source,str(path)) if t.kind not in ('space','comment')]
        keys=[t.text.lower() for t in tokens]
        impl=keys.index('implementation')
        routine=next(i for i in range(impl,len(keys)-1) if keys[i:i+2]==['function','crc161'])
        body=next(i for i in range(routine,len(keys)) if keys[i]=='begin')
        counter=next(i for i in range(routine,body) if keys[i:i+4]==['i',':','integer',';'])
        loop=next(i for i in range(body,len(keys)) if keys[i]=='for')
        assert keys[loop:loop+10]==['for','i',':=','0','to','(','size','-','1',')']
        edits[path]=[(tokens[counter+2].start,tokens[counter+2].end,'LongInt'),
                     (tokens[loop].start,tokens[loop].start,'if size <> 0 then '),
                     (tokens[loop+6].start,tokens[loop+6].start,'LongInt('),
                     (tokens[loop+6].end,tokens[loop+6].end,')')]
        applied.append({'id':'crc16-word-count','version':1,'source':str(path),'sha256':CRC16_AERO_SHA256,
                        'behavior':'crc161 uses a signed 32-bit loop counter, widens size before subtracting 1 and skips an empty input; Word counts above 32768 are processed. Caller must supply a valid readable buffer.'})
    if 'goz-systick-reload' in requested:
        matches = [(path, text) for path, text in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == GOZ_TIMING_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: goz-systick-reload requires exactly one unchanged GozStend uTiming source, SHA-256 '
                             + GOZ_TIMING_SHA256)
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning goz-systick-reload')
        before, after = 'STK_LOAD:=0xFFFFFFFF;', 'STK_LOAD:=0x00FFFFFF;'
        assert source.count(before) == 1 and len(before) == len(after)
        start = source.index(before)
        edits[path] = [(start, start+len(before), after)]
        applied.append({'id': 'goz-systick-reload', 'version': 1, 'source': str(path), 'sha256': GOZ_TIMING_SHA256,
                        'stage': 'before-preprocess', 'behavior': 'Use the maximum 24-bit SysTick reload value in InitMainTimer'})
    return edits, applied


def prepare_fixed_sources(inputs, source_texts, requested):
    edits, applied = plan_fixes(inputs, source_texts, requested)
    early = {row['source'] for row in applied if row.get('stage') == 'before-preprocess'}
    prepared = []
    for path, text in zip(inputs, source_texts):
        if str(path) in early:
            for start, end, replacement in edits.pop(path):
                # The checked literal must change before lowering and preserve diagnostic positions.
                assert end - start == len(replacement)
                text = text[:start] + replacement + text[end:]
        prepared.append(text)
    return prepared, edits, applied
