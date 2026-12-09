"""Verify the primitive record scopes in GOZ-Shuttle."""
from .eth_mmio_f767 import pin_sources
from .with_scopes import ApprovedWith


FIX = 'goz-shuttle-primitive-with'
TARGET = 'STM32F767ZI'
SOURCE = 'umaincycle'
MODULES = {
    SOURCE:'8be242abeccd0d183ab3015bf1ad9fc2a3358059c56f794a7c4f2cf03299b82e',
    'utrack':'838a601b402b72302240f9a90309f1bfa4fa7b3e489af567102f1c7b14d34318',
    'ulighthouse':'e0ba3bab3d8939ac519b1ccb3e9f5bdc9f5a6a45029320fd917bedefae2e70cb',
    'ulibproc':'7199923a421148d3e69a37b930047065856cbaed2d8e3e0994f3b4cc75b81f63',
}
HEADER = 'with arpr [ 0 ] do begin'.split()
TRACK_HEADER = 'with arpr [ trst . primcount ] do begin'.split()
TRACK_BODY = ('if trst . primcount = 0 then begin disttofinish := 0.0 ; end else begin '
              'disttofinish := arpr [ trst . primcount - 1 ] . disttofinish + '
              'arpr [ trst . primcount - 1 ] . len ; end ;').split()
INIT_HEADER = 'with trst do begin'.split()
INIT_BODY = ('primcount := 0 ; trst . pt_x := 0.0 ; trst . pt_y := 0.0 ; '
             'pt_cosfi := 1.0 ; pt_sinfi := 0.0 ;').split()
CONSTELLATION_FIELDS = ('distltol','lx0','ly0','lx1','ly1')
FIELD_WINDOW_REALS = ('fieldwinx','fieldwiny','fieldwincosfi','fieldwinsinfi','fieldwintargetx',
                      'fieldwintargety','fieldlevelfull','fieldlevelempty','fieldglinlx','fieldglinly',
                      'fieldglinlficosang','fieldglinlfisinang','fieldglinbx','fieldglinby',
                      'fieldglinbficosang','fieldglinbfisinang')
PRIMITIVE_FIELDS = {'kspeed','stylepr','x1','y1','x2','y2','xc','yc','rad','ang1','ang2','dir','len'}
READ_HEX = ':= {reader} ( str , s , er ) ; if er = - 1 then exit ;'
ARRAY = 'arpr : array [ 0 .. cprimitivemaxcount - 1 ] of tprimitive ;'.split()
COORDINATES = ('fieldwintargetx','fieldwintargety','fieldwinx','fieldwiny')
COORDINATE_ORDERS = (('x1','y1','x2','y2'),('x2','y2','x1','y1'))
MEMBERS = {'stylepr','x1','y1','x2','y2','kspeed','len'}
EXPORTS = {'utrack':{'arpr'},'ulighthouse':{'fieldwindow','sprline','tprimitive','cprimitivemaxcount'},
           'ulibproc':{'dist2'}}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs,texts):
    modules = pin_sources(inputs,texts,MODULES,fail)
    return {'id':FIX,'version':5,'stage':'frontend','source':modules[SOURCE],'sha256':MODULES[SOURCE],
            'modules':modules,
            'behavior':'Preserve verified primitive, track state and lighthouse record scopes'}


def verify_project(modules,applied,target):
    selected = next((row for row in applied if row['id']==FIX),None)
    if selected is None:
        return {}
    if target!=TARGET:
        fail(f'requires {TARGET}')

    from .scoped_aliases import declared_names
    from .sbit_bindings import public_names

    expected_paths=selected['modules']
    active={m.name:m for m in modules if m.is_unit and expected_paths.get(m.name)==m.path}
    if active.keys()!=expected_paths.keys():
        fail('requires all four verified units')
    cycle=active[SOURCE]
    track=active['utrack']
    lighthouse=active['ulighthouse']
    sensitive=set().union(*EXPORTS.values())
    if any(cycle.keys[i] in sensitive for i in declared_names(cycle)):
        fail('found a local declaration conflicting with a verified array, constant or parser')
    direct={name for name,position in cycle.imports if cycle.public(position)}
    if not EXPORTS.keys()<=direct:
        fail('requires the direct imports of the verified array, record and Dist2')
    for visible in (m for m in modules if m.is_unit and m.name in direct):
        if public_names(visible) & sensitive != EXPORTS.get(visible.name,set()):
            fail(f'but {visible.name} conflicts with the verified declarations')
    track_declarations=declared_names(track)
    arrays=[i for i in track_declarations if track.keys[i]=='arpr']
    if len(arrays)!=1 or not track.public(arrays[0]) or track.keys[arrays[0]:arrays[0]+len(ARRAY)]!=ARRAY:
        fail('requires the verified public arPr array')
    states=[i for i in track_declarations if track.keys[i]=='trst']
    if (len(states)!=1 or not track.public(states[0])
            or track.keys[states[0]:states[0]+4]!=['trst',':','ttrackstate',';']):
        fail('requires a single unshadowed public track state')
    track_scopes=track_verified_scopes(track)
    init=track_init_scope(track)
    lighthouse_scopes=(constellation_scope(lighthouse), primitive_load_scope(lighthouse),
                       field_window_scope(lighthouse))
    return {cycle.path:verified_scopes(cycle), track.path:{**track_scopes, init.start:init},
            lighthouse.path:{scope.start:scope for scope in lighthouse_scopes}}


def verified_scopes(cycle):
    locations=[i for i,key in enumerate(cycle.keys) if key=='with']
    if len(locations)!=len(COORDINATE_ORDERS):
        fail('requires exactly two verified WITH statements')
    scopes={}
    for start,order in zip(locations,COORDINATE_ORDERS):
        body='stylepr := sprline ;'.split()
        for field,coord in zip(order,COORDINATES):
            body.extend(f'{field} := fieldwindow . {coord} ;'.split())
        body.extend('kspeed := 0.2 ; len := dist2 ( x1 , y1 , x2 , y2 ) ;'.split())
        body_start=start+len(HEADER)
        end=body_start+len(body)
        if cycle.keys[start:end+2]!=HEADER+body+['end',';']:
            fail('requires the measured field assignments and order')
        fields=frozenset(cycle.tokens[i].start for i in range(body_start,end) if cycle.keys[i] in MEMBERS)
        scopes[start]=ApprovedWith(start,end,fields)
    return scopes


def track_verified_scopes(track):
    locations=[i for i,key in enumerate(track.keys) if key=='with' and track.keys[i+1]=='arpr']
    if len(locations)!=2:
        fail('requires exactly two indexed track distance scopes')
    scopes={}
    for start in locations:
        body_start=start+len(TRACK_HEADER)
        end=body_start+len(TRACK_BODY)
        if track.keys[start:end+2]!=TRACK_HEADER+TRACK_BODY+['end',';']:
            fail('requires the verified track index and distance assignments')
        fields=frozenset(track.tokens[i].start for i in range(body_start,end)
                         if track.keys[i:i+2]==['disttofinish',':='])
        scopes[start]=ApprovedWith(start,end,fields)
    return scopes


def track_init_scope(track):
    candidates=[i for i,key in enumerate(track.keys) if key=='with' and track.keys[i+1]=='trst']
    if len(candidates)!=1:
        fail('requires a single TrackInit WITH statement')
    start,=candidates
    body_start=start+len(INIT_HEADER)
    end=body_start+len(INIT_BODY)
    if (track.keys[start-6:start]!='procedure trackinit ( ) ; begin'.split()
            or track.keys[start:end+2]!=INIT_HEADER+INIT_BODY+['end',';']):
        fail('requires the verified TrackInit assignments and record ownership')
    implicit={'primcount','pt_cosfi','pt_sinfi'}
    fields=frozenset(track.tokens[i].start for i in range(body_start,end) if track.keys[i] in implicit)
    return ApprovedWith(start,end,fields)


def hex_assignments(fields, reader='mhextorealhl'):
    reading=READ_HEX.format(reader=reader).split()
    return [token for field in fields for token in (field,*reading)]


def constellation_scope(lighthouse):
    return lighthouse_scope(lighthouse,'arconstellations','constellationscount',
                            'cconstellationsmaxcount - 1','tconstellations',
                            hex_assignments(CONSTELLATION_FIELDS),set(CONSTELLATION_FIELDS))


def primitive_load_scope(lighthouse):
    body=hex_assignments(('kspeed',))
    body+=hex_assignments(('stylepr',),'mhextobyte')
    body+='if ( stylepr and 0x0f ) = sprline then begin'.split()
    body+=hex_assignments(('x1','y1','x2','y2'))
    body+=('xc := 0.0 ; yc := 0.0 ; rad := 0.0 ; ang1 := 0.0 ; ang2 := 0.0 ; dir := 0.0 ; '
           'len := dist2 ( x1 , y1 , x2 , y2 ) ; end ; if ( stylepr and 0x0f ) = sprarc then begin').split()
    body+=hex_assignments(('xc','yc','rad','ang1','ang2'))
    body+=hex_assignments(('dir',),'mhextobyte')
    body+=('ang := ang1 * deg ; x1 := xc + rad * cos ( ang ) ; y1 := yc + rad * sin ( ang ) ; '
           'ang := ang2 * deg ; x2 := xc + rad * cos ( ang ) ; y2 := yc + rad * sin ( ang ) ; '
           'ang := dir * ( ang2 - ang1 ) ; while ang < 0 do ang := ang + 360 ; '
           'len := ang * deg * rad ; end ;').split()
    return lighthouse_scope(lighthouse,'arprimload','primloadcount','cprimitivemaxcount','tprimitive',
                            body,PRIMITIVE_FIELDS)


def field_window_scope(lighthouse):
    body=hex_assignments(('fieldwintype',),'mhextobyte')+hex_assignments(FIELD_WINDOW_REALS)
    return lighthouse_scope(lighthouse,'arfieldwindows','fieldwindowloadcount','cfieldwindowsmaxcount',
                            'tfieldwindow',body,{'fieldwintype',*FIELD_WINDOW_REALS})


def lighthouse_scope(lighthouse,array,counter,bound,element,body,members):
    from .scoped_aliases import declared_names

    keys=lighthouse.keys
    declarations=declared_names(lighthouse)
    arrays=[i for i in declarations if keys[i]==array]
    declaration=f'{array} : array [ 0 .. {bound} ] of {element} ;'.split()
    if (len(arrays)!=1 or (lighthouse.is_unit and not lighthouse.public(arrays[0]))
            or keys[arrays[0]:arrays[0]+len(declaration)]!=declaration):
        fail(f'requires a single unshadowed {array} array of the measured type')
    starts=[i for i,key in enumerate(keys) if key=='with' and keys[i+1]==array]
    if len(starts)!=1:
        fail(f'requires exactly one indexed {array} scope')
    start,=starts
    header=f'with {array} [ mainvar . lighthousestate . {counter} ] do begin'.split()
    body_start=start+len(header)
    end=body_start+len(body)
    if keys[start:end+2]!=header+body+['end',';']:
        fail(f'requires the measured {array} field writes, reads and error checks')
    fields=frozenset(lighthouse.tokens[i].start for i in range(body_start,end) if keys[i] in members)
    return ApprovedWith(start,end,fields)


def direction_edit(tokens, scopes):
    """Use the integer spelling for the measured ShortInt zero store."""
    if not isinstance(scopes,dict):
        return []
    keys=[token.text.lower() for token in tokens]
    for scope in scopes.values():
        if keys[scope.start:scope.start+2]!=['with','arprimload']:
            continue
        matches=[i+2 for i in range(scope.start,scope.end) if keys[i:i+4]==['dir',':=','0.0',';']]
        if len(matches)!=1:
            fail('requires a single exact zero for the primitive direction')
        zero=tokens[matches[0]]
        return [(zero.start,zero.end,'0')]
    return []
