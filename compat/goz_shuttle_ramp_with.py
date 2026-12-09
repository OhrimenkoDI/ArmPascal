"""Exact direct-record WITH scopes for the pinned Shuttle drive unit."""
from .eth_mmio_f767 import pin_sources
from .records import record_definitions
from .scoped_aliases import declared_names
from .with_scopes import ApprovedWith, structured_with_end


FIX = 'goz-shuttle-ramp-with'
TARGET = 'STM32F767ZI'
SOURCE = 'udrivefunmit'
MODULES = {
    SOURCE:'199752272618c4969fbf2434dfeeddbc4d48be4f4f7e06b42e900ed6c9a4bbc6',
    'uperf':'3ed1e26171b15c1280c1bc614445b08ce58578af5e35a1be420a072d55f1703f',
}
RECORD = 'tspeedrampdata'
OWNERS = ('srdl','srdr','srdlift')
FIELD_SEQUENCE = (
    ('vdiv run_state direction drive0','byte'),
    ('min_delay','real'),
    ('step_delay rest','dword'),
    ('vmod last_accel_delay','real'),
    ('decel_start decel_count accel_count step_count vstep','longint'),
    ('max_s_lim accel_lim','dword'),
    ('v0 v1 dt','real'),
    ('ttimer','dword'),
    ('maxspeed setaccel setdecel setspeed','real'),
)
STOP_FIELDS = {'run_state','decel_count','accel_count'}
INIT_FIELDS = {'vdiv','direction','drive0','v0','v1'}
STOP_CASES = ('crsaccel : begin accel_count := - accel_count div 2 ; run_state := crsdecel ; end ; '
              'crsrun : begin accel_count := decel_count div 2 ; run_state := crsdecel ; end ; '
              'crsdecel : begin accel_count := accel_count div 2 ; run_state := crsdecel ; end '
              'else run_state := crsstop ; end ;').split()
STOP_START = 'procedure setstop ( ) ; begin odometr_nvic_intdisabled ( ) ;'.split()
STOP_END = 'odometr_nvic_intenable ( ) ; end ;'.split()
INIT_START = 'procedure driveinit ( ) ;'.split()
STATE_NUMBERS = ('crsstop','crsaccel','crsdecel','crsrun','crsspeed')
DRIVES = dict(zip(OWNERS,('cdriveleft','cdriverigth','cdrivelift')))


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs,texts):
    selected = pin_sources(inputs,texts,MODULES,fail)
    return {'id':FIX,'version':1,'stage':'frontend','source':selected[SOURCE],
            'sha256':MODULES[SOURCE],'modules':selected,
            'behavior':'Qualify fields in the six verified direct RampData scopes'}


def verify_owner(module):
    records = [record for record in record_definitions(module.tokens,{}) if record['name']==RECORD]
    if len(records)!=1:
        fail('requires a single exact RampData record')
    record, = records
    fields = record['fields']
    expected = [(name,('named',kind)) for names,kind in FIELD_SEQUENCE for name in names.split()]
    if (fields is None or record['packed'] or (module.is_unit and not module.public(record['start']))
            or [(name,kind) for name,kind in fields.items() if name]!=expected):
        fail('requires the measured plain 84-byte RampData layout')
    names = {key:[] for key in (*OWNERS,RECORD,'mstrackgoon')}
    for index in declared_names(module):
        if module.keys[index] in names:
            names[module.keys[index]].append(index)
    positions = [names[name] for name in OWNERS]
    if any(len(entries)!=1 for entries in positions) or names[RECORD]!=[record['start']-2]:
        fail('requires three unshadowed direct RampData objects and type')
    first = positions[0][0]
    declaration = 'srdl , srdr , srdlift : tspeedrampdata ;'.split()
    if (positions!=[[first],[first+2],[first+4]]
            or module.keys[first:first+len(declaration)]!=declaration
            or (module.is_unit and not module.public(first))):
        fail('requires the exact srdL, srdR and srdLift storage declaration')
    return names['mstrackgoon']


def expected_scope(owner, initialization):
    if initialization:
        drive = DRIVES[owner]
        return f'vdiv := 0 ; direction := cdirup ; drive0 := {drive} ; v0 := 0.0 ; v1 := 0.0 ;'.split()
    call = ('setspeedlift ( 0.0 ) ;' if owner=='srdlift' else
            'setspeedlr ( srdl , 0.0 , srdr , 0.0 ) ; mstrackgoon := 0 ;')
    return ('case run_state of crsspeed : begin '+call+' end ;').split()+STOP_CASES


def verified_scopes(module):
    verify_owner(module)
    keys = module.keys
    starts = [index for index,key in enumerate(keys) if key=='with']
    if len(starts)!=6:
        fail('requires exactly six RampData WITH statements')
    scopes = {}
    for index,(start,owner) in enumerate(zip(starts,(*OWNERS,*OWNERS))):
        initialization = index>=3
        header = f'with {owner} do begin'.split()
        body = expected_scope(owner,initialization)
        end = start+len(header)+len(body)
        if keys[start:end+2]!=header+body+['end',';'] or structured_with_end(module.tokens,keys,start)!=end:
            fail(f'found an altered RampData WITH for {owner}')
        if index in (1,2,4,5) and start!=scopes[starts[index-1]].end+2:
            fail('requires the measured order of the adjacent scopes')
        permitted = INIT_FIELDS if initialization else STOP_FIELDS
        positions = frozenset(module.tokens[slot].start for slot in range(start+len(header),end)
                              if keys[slot] in permitted)
        scopes[start] = ApprovedWith(start,end,positions)
    if (keys[starts[0]-len(STOP_START):starts[0]]!=STOP_START
            or keys[scopes[starts[2]].end+2:scopes[starts[2]].end+2+len(STOP_END)]!=STOP_END):
        fail('requires the measured SetStop calls around the three CASE scopes')
    preceding = [index for index in range(starts[2]+1,starts[3]) if keys[index] in ('procedure','function')]
    if not preceding or keys[preceding[-1]:preceding[-1]+len(INIT_START)]!=INIT_START:
        fail('requires the last three scopes in DriveInit')
    return scopes


def verify_project(modules,selected,target):
    from .sbit_bindings import public_names

    if target!=TARGET:
        fail(f'requires {TARGET}')
    paths = selected['modules']
    owners = {name:[module for module in modules if module.name==name and module.is_unit]
              for name in MODULES}
    if any(len(units)!=1 or units[0].path!=paths[name] for name,units in owners.items()):
        fail('requires the two unchanged source owners')
    drive,perf = owners[SOURCE][0],owners['uperf'][0]
    local_track = verify_owner(drive)
    imports = {name for name,position in drive.imports if drive.public(position)}
    if 'uperf' not in imports or local_track:
        fail('requires an unshadowed direct uPerf import')
    visible = [module for module in modules if module.is_unit and module.name in imports and 'mstrackgoon' in public_names(module)]
    if visible!=[perf]:
        fail('requires uPerf as the unique exported owner of msTrackGoOn')
    declarations = declared_names(perf)
    for declaration in ('mstrackgoon : sbit at mainstatus . 1 ;',
                        'mainstatus : dword ; absolute 0x2000f000 ;'):
        expected = declaration.split()
        candidates = [i for i in declarations if perf.keys[i]==expected[0]]
        if (len(candidates)!=1 or not perf.public(candidates[0])
                or perf.keys[candidates[0]:candidates[0]+len(expected)]!=expected):
            fail('requires the measured fixed MainStatus bit 1 alias')
    return drive,verified_scopes(drive)


def explicit_field_edits(module,scopes):
    edits = []
    tokens = module.tokens
    for start,scope in scopes.items():
        owner = tokens[start+1].text+'.'
        edits.append((tokens[start].start,tokens[start+3].start,''))
        edits.extend((position,position,owner) for position in sorted(scope.field_positions))
    return edits


def apply_project(prepared, inputs, applied, target):
    selected=next((fix for fix in applied if fix['id']==FIX),None)
    if selected is None:
        return prepared
    from .callback_project import Module
    from .frontend import tokenize
    from .preprocessor import insert_mapped_text

    modules=[Module([token for token in tokenize(text,str(path)) if token.kind not in ('comment','space')],
                    str(path)) for path,(text,_) in zip(inputs,prepared)]
    drive,scopes=verify_project(modules,selected,target)
    index=next(i for i,path in enumerate(inputs) if str(path)==drive.path)
    original,mapping=prepared[index]
    text=original
    edits=explicit_field_edits(drive,scopes)
    for start,end,_ in edits:
        if start!=end:
            blank=''.join(character if character.isspace() else ' ' for character in text[start:end])
            text=text[:start]+blank+text[end:]
    mapping={**mapping,'text':text}
    for start,end,addition in sorted(edits,reverse=True):
        if start==end:
            text,mapping=insert_mapped_text(mapping,start,addition)
    result=prepared.copy()
    result[index]=text,mapping
    return result
