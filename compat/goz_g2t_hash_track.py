"""Preserve the four archived STRH assignments to GOZ-G2T HashTrack."""

from .eth_mmio_f767 import pin_sources
from .goz_g2t_primitive_with import MODULES as PRIMITIVE_MODULES
from .goz_shuttle_display import hash_track_word_edits

FIX='goz-g2t-hash-track'
SOURCE='umaincycle'
SHA=PRIMITIVE_MODULES[SOURCE]
MAIN_VAR_SHA='b35e93a4a9ddc3e27a51c587a5db5deb0e267c4f6b5d8de79b0cdf19376241cc'


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs,texts,edits):
    from .frontend import tokenize

    selected=pin_sources(inputs,texts,{SOURCE:SHA,'umainvar':MAIN_VAR_SHA},fail)
    path,=(item for item in inputs if str(item)==selected[SOURCE])
    source=next(text for item,text in zip(inputs,texts) if item==path)
    tokens=[token for token in tokenize(source,str(path)) if token.kind not in ('comment','space')]
    edits.setdefault(path,[]).extend(hash_track_word_edits(tokens,fail))
    return {'id':FIX,'stage':'frontend','source':str(path),'version':1,'sha256':SHA,
            'modules':selected,'behavior':'Retain the two high/low Word store pairs and their order'}
