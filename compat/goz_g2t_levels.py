"""Preserve the measured 16-bit integer conversions in GOZ-G2T MainCycle."""

from .eth_mmio_f767 import pin_sources
from .goz_g2t_primitive_with import MODULES

FIX='goz-g2t-main-level'


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs,texts,edits):
    from .frontend import tokenize

    digest=MODULES['umaincycle']
    selected=pin_sources(inputs,texts,{'umaincycle':digest},fail)
    path=next(path for path in inputs if str(path)==selected['umaincycle'])
    source=next(text for item,text in zip(inputs,texts) if item==path)
    tokens=[token for token in tokenize(source,str(path)) if token.kind not in ('comment','space')]
    keys=[token.text.lower() for token in tokens]
    uses=tokens[keys.index('uses')].end
    selected_edits=[(uses,uses,' APCGozWindowReal,')]
    for name in ('FieldLevelFull','FieldLevelEmpty'):
        pattern=f'vlevel := word ( fieldwindow . {name.lower()} ) ;'.split()
        sites=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(sites)!=2:
            fail(f'requires two verified `{name}` conversions')
        for i in sites:
            code=f'System.Word(APCGozWindowReal.LegacyF32ToUInt32(FieldWindow.{name}))'
            selected_edits.append((tokens[i+2].start,tokens[i+len(pattern)-2].end,code))
    for index in range(1, 5):
        name = f'tmpActualSpeed_{index}'
        assignment = f'aruzparam [ {index} ] . setpointspeed := {name.lower()} * cmetrpersec ;'.split()
        sites = [i for i in range(len(keys)) if keys[i:i+len(assignment)] == assignment]
        if len(sites) != 1:
            fail(f'requires the verified channel {index} Real32 speed conversion')
        i = sites[0]
        # The archived constant-folding result is $46C11328. FPC rounds the
        # original expression for cMetrPerSec one ULP higher.
        code = (f'System.SmallInt(APCGozWindowReal.LegacyF32ToInt32('
                f'System.Single({name}) * System.Single(24713.578125)))')
        selected_edits.append((tokens[i+7].start, tokens[i+9].end, code))
    assignment = 'vlevel := cleveldw ;'.split()
    sites = [i for i in range(len(keys)) if keys[i:i+len(assignment)] == assignment]
    if len(sites) != 1:
        fail('requires a single folded cLevelDw assignment')
    level = tokens[sites[0]+2]
    selected_edits.append((level.start, level.end, '860'))
    edits.setdefault(path,[]).extend(selected_edits)
    return {'id':FIX,'stage':'frontend','version':1,'source':str(path),'sha256':digest,
            'behavior':'Retain the archive Real32 conversions and low 16-bit results'}
