"""Verify the two archived fixed-index primitive record scopes in GOZ-G2T."""

from .eth_mmio_f767 import pin_sources
from .sbit_bindings import public_names
from .scoped_aliases import declared_names
from .with_scopes import ApprovedWith


FIX = 'goz-g2t-primitive-with'
TARGET = 'STM32F767ZI'
MODULES = {
    'umaincycle': '1a131e9a5e2b4c532a2d9ea4b98748313b615ba784c31be7b00ffaed96be89db',
    'utrack': '236c4631f361266d9ba295d92ca280d935312090a295f5f7d684c4b48b3f5a65',
    'ulighthouse': '7fcde927fe6ea275833f4441a4f9447ec8aa321dec0b985416117dc755a2ad85',
    'ulibproc': 'e3e3e9be5bcb0d32f8e91682ef42a89ce74c5ce72a8f1955aff6efe588c12d49',
    'utranslate': 'cac7dd77871bad18451bb0ded13180812ccefa2d223b6b099b178425f0e4e4ac',
}
HEADER = 'with arpr [ 0 ] do begin'.split()
ARRAY = 'arpr : array [ 0 .. cprimitivemaxcount - 1 ] of tprimitive ;'.split()
FIELDS = ('x1','y1','x2','y2')
COORDINATES = (
    ('fieldwintargetx','fieldwintargety','fieldwinx','fieldwiny'),
    ('fieldwinx','fieldwiny','fieldwintargetx','fieldwintargety'),
)
MEMBERS = {'stylepr','x1','y1','x2','y2','kspeed','len'}
EXPORTS = {'utrack':{'arpr'}, 'ulighthouse':{'fieldwindow','sprline','tprimitive','cprimitivemaxcount'},
           'ulibproc':{'dist2'}}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs, texts):
    modules = pin_sources(inputs, texts, MODULES, fail)
    return {'id':FIX, 'version':1, 'stage':'frontend', 'source':modules['umaincycle'],
            'sha256':MODULES['umaincycle'], 'modules':modules,
            'behavior':'Preserve the two arPr[0] coordinate scopes and their distinct input order'}


def verify_project(modules, applied, target):
    matches = [item for item in applied if item['id'] == FIX]
    if not matches:
        return {}
    if target != TARGET or len(matches) != 1:
        fail(f'requires one verified profile for {TARGET}')
    profile, = matches
    paths = profile['modules']
    active = {module.name:module for module in modules
              if module.is_unit and paths.get(module.name) == module.path}
    if active.keys() != MODULES.keys():
        fail('requires all five verified units')
    cycle, track = active['umaincycle'], active['utrack']
    declared = declared_names(cycle)
    sensitive = set().union(*EXPORTS.values())
    if any(cycle.keys[i] in sensitive for i in declared):
        fail('found a local declaration conflicting with the verified array or exported names')
    direct = {name for name,position in cycle.imports if cycle.public(position)}
    if not EXPORTS.keys() <= direct:
        fail('requires direct imports for the verified array, fields, and distance function')
    for unit in modules:
        if unit.is_unit and unit.name in direct and public_names(unit) & sensitive != EXPORTS.get(unit.name,set()):
            fail(f'but {unit.name} conflicts with the verified declarations')
    arrays = [i for i in declared_names(track) if track.keys[i] == 'arpr']
    if (len(arrays) != 1 or not track.public(arrays[0])
            or track.keys[arrays[0]:arrays[0]+len(ARRAY)] != ARRAY):
        fail('requires the verified public arPr definition')
    from .goz_shuttle_primitive_with import (constellation_scope, field_window_scope, primitive_load_scope,
                                             track_init_scope, track_verified_scopes)

    init=track_init_scope(track)
    lighthouse=active['ulighthouse']
    scopes=(constellation_scope(lighthouse), primitive_load_scope(lighthouse), field_window_scope(lighthouse))
    translate=active['utranslate']
    return {cycle.path:verified_scopes(cycle),
            translate.path:verified_translate_scopes(translate),
            track.path:{**track_verified_scopes(track),init.start:init},
            lighthouse.path:{scope.start:scope for scope in scopes}}


def verified_scopes(cycle):
    locations = [i for i,key in enumerate(cycle.keys) if key == 'with']
    if len(locations) != len(COORDINATES):
        fail('requires exactly two fixed-index primitive scopes')
    scopes = {}
    for start,coordinates in zip(locations,COORDINATES,strict=True):
        body = 'stylepr := sprline ;'.split()
        for field,coord in zip(FIELDS,coordinates,strict=True):
            body.extend(f'{field} := fieldwindow . {coord} ;'.split())
        body.extend('kspeed := 0.2 ; len := dist2 ( x1 , y1 , x2 , y2 ) ;'.split())
        body_start = start+len(HEADER)
        end = body_start+len(body)
        if cycle.keys[start:end+2] != HEADER+body+['end',';']:
            fail('requires the measured field assignments and coordinate read order')
        fields = frozenset(cycle.tokens[i].start for i in range(body_start,end) if cycle.keys[i] in MEMBERS)
        scopes[start] = ApprovedWith(start,end,fields)
    return scopes


def verified_translate_scopes(module):
    from .goz_g2t_manual_stop import TRACK_ASSIGNMENTS

    starts=[i for i,key in enumerate(module.keys) if key=='with']
    if len(starts)!=2:
        fail('requires both coordinate reset scopes')
    fields={'pt_x','pt_y','pt_cosfi','pt_sinfi'}
    result={}
    for start in starts:
        end=start+len(TRACK_ASSIGNMENTS)-1
        if module.keys[start:end+1]!=TRACK_ASSIGNMENTS:
            fail('requires the archived coordinate reset assignment order')
        members=frozenset(module.tokens[i].start for i in range(start,end) if module.keys[i] in fields)
        result[start]=ApprovedWith(start,end,members)
    return result
