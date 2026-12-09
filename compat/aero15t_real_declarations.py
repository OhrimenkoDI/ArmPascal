"""Normalize the measured Aero15t binary32 declarations without a Double alias."""

from .eth_mmio_f767 import pin_sources
from .goz_window_strtofloat import TARGET


FIX = 'aero15t-real-declarations'
SOURCES = {
    'umodeldata': '782abe801e747786ae75a550e99d006150b344a825ad35a3123078e7dd03dae8',
    'ugeometry': '7d4711eb965799037702a7263bc2164c24d148a60f6784570c9852f4b233f3cc',
}
MODEL = 'caccerul : double = 2.5 ;'.split()
GEOMETRY_ARGUMENTS = ('function closestpointonline ( var l : tline ; var p : tpoint ; '
                      'var p4 : tpoint ; var cosfi4 : double ; var sinfi4 : double ; '
                      'par : boolean ) : boolean ;').split()
GEOMETRY_LOCALS = 'var sqrx10 , sqry10 , sumsqrxy , dx10 , dy10 , t4 : double ;'.split()


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs, texts):
    modules = pin_sources(inputs, texts, SOURCES, fail)
    return {'id':FIX, 'version':1, 'stage':'frontend', 'source':modules['umodeldata'],
            'sha256':SOURCES['umodeldata'], 'modules':modules,
            'behavior':'Retain binary32 constant and geometry declaration widths'}


def edits_for(tokens, module):
    keys = [token.text.casefold() for token in tokens]
    if keys[:3] != ['unit',module,';'] or 'implementation' not in keys:
        fail('requires a verified model or geometry unit')

    def locate(pattern):
        found = [i for i in range(len(keys)) if keys[i:i+len(pattern)] == pattern]
        if len(found) != 1:
            fail('requires one unchanged declaration in '+module)
        return found[0]

    edits = []
    if module == 'umodeldata':
        declaration = locate(MODEL)
        verified = {declaration+2}
    else:
        implementation = locate(GEOMETRY_ARGUMENTS)
        public = locate(['real' if key == 'double' else key for key in GEOMETRY_ARGUMENTS])
        locals_ = locate(GEOMETRY_LOCALS)
        boundary = keys.index('implementation')
        if not public < boundary < implementation or locals_ != implementation+len(GEOMETRY_ARGUMENTS):
            fail('requires the public Real geometry arguments and measured implementation')
        verified = {implementation+i for i,key in enumerate(GEOMETRY_ARGUMENTS) if key == 'double'}
        verified.add(locals_+len(GEOMETRY_LOCALS)-2)
        point = 'function point ( px , py : real ; ) : tpoint ;'.split()
        sites = [i for i in range(len(keys)) if keys[i:i+len(point)] == point]
        if len(sites) != 2 or not sites[0] < boundary < sites[1]:
            fail('requires both Point headers with a trailing formal delimiter')
        for site in sites:
            delimiter = tokens[site+point.index(';')]
            edits.append((delimiter.start,delimiter.end,''))
    if {i for i,key in enumerate(keys) if key == 'double'} != verified:
        fail('found a Double outside the measured binary32 declarations')
    return edits + [(tokens[i].start,tokens[i].end,'Real') for i in sorted(verified)]


def apply_project(prepared, inputs, applied, target):
    selected = next((fix for fix in applied if fix['id'] == FIX),None)
    if selected is None:
        return prepared
    if target != TARGET:
        fail(f'requires {TARGET}')
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    result = prepared.copy()
    for module,path in selected['modules'].items():
        index = next(i for i,source in enumerate(inputs) if str(source) == path)
        source,mapping = prepared[index]
        tokens = [token for token in tokenize(source,path) if token.kind not in ('comment','space')]
        result[index] = replace_mapped_text(mapping,edits_for(tokens,module))
    return result


COORDINATE_FIX = 'aero15t-coordinate-table'
COORDINATE_SOURCE = 'ublockmodel'
COORDINATE_SHA = '978935711c2c6a0e54537c8b79ec6c14fcdf7a812bba6b25a22909c639046145'
COORDINATE_TABLE = (
    'cxy : array [ 1 .. 4 ] of tcblockcoord = ( '
    '( cbasex / 2.0 , - cbasey / 2.0 ) , ( cbasex / 2.0 , cbasey / 2.0 ) , '
    '( - cbasex / 2.0 , cbasey / 2.0 ) , ( - cbasex / 2.0 , - cbasey / 2.0 ) ) ;'
).split()


def plan_coordinate_table(inputs, texts, edits, applied):
    from .frontend import tokenize

    def diagnostic(reason):
        raise ValueError(f'FIX001: {COORDINATE_FIX} {reason}')

    paths = pin_sources(inputs, texts, {COORDINATE_SOURCE:COORDINATE_SHA, 'umodeldata':SOURCES['umodeldata']},
                        diagnostic)
    path, source = next((path,text) for path,text in zip(inputs,texts) if str(path) == paths[COORDINATE_SOURCE])
    tokens = [token for token in tokenize(source) if token.kind not in ('comment','space')]
    keys = [token.text.casefold() for token in tokens]
    shape = 'tcblockcoord = record x , y : real ; end ;'.split()
    if sum(keys[i:i+len(shape)] == shape for i in range(len(keys))) != 1:
        diagnostic('requires one original record with X and Y Real fields')
    tables = [i for i in range(len(keys)) if keys[i:i+len(COORDINATE_TABLE)] == COORDINATE_TABLE]
    if len(tables) != 1:
        diagnostic('requires the original four coordinate pairs')

    start, = tables
    change = []
    for offset,key in enumerate(COORDINATE_TABLE[:-1]):
        if key == '(' and COORDINATE_TABLE[offset+1] != '(':
            token = tokens[start+offset+1]
            change.append((token.start,token.start,'X: '))
        elif key == ',' and COORDINATE_TABLE[offset+1] != '(':
            token = tokens[start+offset]
            change.append((token.start,token.end,'; Y: '))
    edits.setdefault(path,[]).extend(change)
    applied.append({'id':COORDINATE_FIX,'stage':'frontend','version':1,'source':str(path),
                    'sha256':COORDINATE_SHA,'requirements':{paths['umodeldata']:SOURCES['umodeldata']},
                    'behavior':'Name the two Real fields in each coordinate array member'})
