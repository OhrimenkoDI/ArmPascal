"""Pin the measured four-byte Double declarations in the two H743 projects."""

from hashlib import sha256


FIX='h743-legacy-double-types'
TARGET='STM32H743VI'
DIGEST='5aed09fa53112297f069eab7aeac2df7c7999ed8567c20e84220a72b4214c71b'
HEADERS=(
    'procedure cossinbetween2vectors ( lx , ly , sx , sy : double ; var cosfi , sinfi : double ) ;'.split(),
    'function statepoint ( lpx0 , lpy0 , lpx1 , lpy1 , ppx , ppy : real ) : double ;'.split(),
)


def verify(fixes,target):
    if FIX in fixes and target!=TARGET:
        raise ValueError(f'FIX001: {FIX} requires {TARGET}')


def plan(inputs,texts,edits,applied):
    from .frontend import tokenize

    matches=[(path,text) for path,text in zip(inputs,texts)
             if path.stem.casefold()=='ulibproc' and sha256(path.read_bytes()).hexdigest()==DIGEST]
    if len(matches)!=1:
        raise ValueError(f'FIX001: {FIX} requires one unchanged uLibProc, SHA-256 {DIGEST}')
    (path,source),=matches
    if path.read_bytes().decode('cp1251')!=source:
        raise ValueError(f'FIX001: {FIX} requires the original source text')
    tokens=[token for token in tokenize(source) if token.kind not in ('space','comment')]
    keys=[token.text.casefold() for token in tokens]
    boundary=keys.index('implementation')
    replacements=[]
    for header in HEADERS:
        starts=[i for i in range(len(keys)) if keys[i:i+len(header)]==header]
        if len(starts)!=2 or not starts[0]<boundary<starts[1]:
            raise ValueError(f'FIX001: {FIX} requires matching declarations and definitions')
        for start in starts:
            for index in range(start,start+len(header)):
                if keys[index]=='double':
                    token=tokens[index]
                    replacements.append((token.start,token.end,'Real  '))
    if len(replacements)!=keys.count('double'):
        raise ValueError(f'FIX001: {FIX} encountered another Double declaration')
    edits.setdefault(path,[]).extend(replacements)
    applied.append({'id':FIX,'version':1,'stage':'before-preprocess','source':str(path),
                    'sha256':DIGEST,'behavior':'Keep the verified binary32 ABI for two legacy declarations'})
