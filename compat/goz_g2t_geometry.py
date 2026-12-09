"""Import the measured binary32 geometry types from the GOZ-G2T snapshot."""

from .eth_mmio_f767 import pin_sources

FIX='goz-g2t-geometry-real'
SOURCE='ugeometry'
SHA='7d4711eb965799037702a7263bc2164c24d148a60f6784570c9852f4b233f3cc'


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs,texts,edits,applied):
    selected=pin_sources(inputs,texts,{SOURCE:SHA},fail)
    path,=(item for item in inputs if str(item)==selected[SOURCE])
    source=next(text for item,text in zip(inputs,texts) if item==path)
    from .frontend import tokenize

    tokens=[token for token in tokenize(source,str(path)) if token.kind not in ('comment','space')]
    keys=[token.text.lower() for token in tokens]
    signature='var cosfi4 : double ; var sinfi4 : double ; par : boolean ) : boolean ;'.split()
    locals_='sqrx10 , sqry10 , sumsqrxy , dx10 , dy10 , t4 : double ;'.split()
    signatures=[i for i in range(len(keys)) if keys[i:i+len(signature)]==signature]
    locals_anchors=[i for i in range(len(keys)) if keys[i:i+len(locals_)]==locals_]
    if len(signatures)!=1 or len(locals_anchors)!=1:
        fail('requires the exact implementation signature and local binary32 scalars')
    at=signatures[0]
    positions={at+3,at+8,locals_anchors[0]+len(locals_)-2}
    if positions!={i for i,key in enumerate(keys) if key=='double'}:
        fail('found a Double use outside the measured implementation')
    point='function point ( px , py : real ; ) : tpoint ;'.split()
    separators=[i+point.index(';') for i in range(len(keys)) if keys[i:i+len(point)]==point]
    if len(separators)!=2:
        fail('requires both Point declarations with the verified trailing separator')
    edits.setdefault(path,[]).extend((tokens[i].start,tokens[i].end,' ') for i in separators)
    edits[path].extend((tokens[i].start,tokens[i].end,'Real  ') for i in sorted(positions))
    applied.append({'id':FIX,'stage':'before-preprocess','source':str(path),'version':1,'sha256':SHA,
                    'behavior':'Match the measured real32 output and local geometry widths'})
