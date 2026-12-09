"""Preserve the measured binary32 CosSinBetween2Vectors in pinned projects."""

import hashlib

from .goz_window_strtofloat import AERO_SOURCE_SHA, G2T_SOURCE_SHA, SHUTTLE_SOURCE_SHA, SOURCE_SHA, TARGET, UNIT


FIX = 'goz-window-vector-real'
SHUTTLE_FIX = 'goz-shuttle-vector-real'
G2T_FIX = 'goz-g2t-vector-real'
AERO_FIX = 'aero15t-vector-real'
PROFILES = {FIX:SOURCE_SHA,SHUTTLE_FIX:SHUTTLE_SOURCE_SHA,G2T_FIX:G2T_SOURCE_SHA,AERO_FIX:AERO_SOURCE_SHA}
STATE_POINT = 'function statepoint ( lpx0 , lpy0 , lpx1 , lpy1 , ppx , ppy : real ) : double ;'.split()
STATE_POINT_BODY = ('begin result := ( ppx - lpx0 ) * ( lpy1 - lpy0 ) - '
                    '( ppy - lpy0 ) * ( lpx1 - lpx0 ) ; end ;').split()
HEADER = 'procedure cossinbetween2vectors ( lx , ly , sx , sy : double ; var cosfi , sinfi : double ) ;'.split()
BODY = ('var z : real ; begin z := sqrt ( lx * lx + ly * ly ) * sqrt ( sx * sx + sy * sy ) ; '
        'if z = 0 then begin cosfi := 1 ; sinfi := 0 ; exit ; end ; '
        'cosfi := ( lx * sx + ly * sy ) / z ; sinfi := sqrt ( 1 - cosfi * cosfi ) ; '
        'if ( lx * sy - ly * sx ) < 0 then sinfi := - sinfi ; end ;').split()
DELEGATE = f'begin\n  {UNIT}.VectorCosSin(Lx, Ly, Sx, Sy, CosFi, SinFi);\nend;'


def fail(message,fix=FIX):
    raise ValueError(f'FIX001: {fix} {message}')


def plan(inputs,texts,*,fix=FIX):
    digest = PROFILES[fix]
    paths = []
    for path,text in zip(inputs,texts):
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() == digest:
            if raw.decode('cp1251') != text:
                fail('source changed while planning verified uLibProc',fix)
            paths.append(str(path))
    if len(paths) != 1:
        fail(f'requires exactly one unchanged uLibProc, SHA-256 {digest}',fix)
    return {'id':fix,'version':1,'stage':'frontend','source':paths[0],'sha256':digest,
            'behavior':'Preserve the binary32 vector ABI and measured native trigonometric square root'}


def source_for_target(applied,target,fpu):
    rows = [row for row in applied if row['id'] in PROFILES]
    if not rows:
        return None
    if len(rows)!=1:
        fail('requires a single vector source profile')
    row,=rows
    if target != TARGET:
        fail(f'requires {TARGET}',row['id'])
    if fpu != 'VFPV3_D16':
        fail('requires the hardware FPU for the measured vector evaluation',row['id'])
    return row['source']


def lower(tokens,selected):
    if not selected:
        return [], set()
    keys = [token.text.lower() for token in tokens]
    if keys[:3] != ['unit','ulibproc',';'] or 'implementation' not in keys:
        fail('requires a verified uLibProc unit')
    boundary = keys.index('implementation')
    declarations = [i-1 for i,key in enumerate(keys) if key == 'cossinbetween2vectors' and keys[i-1] == 'procedure']
    if len(declarations) != 2 or not declarations[0] < boundary < declarations[1]:
        fail('requires one CosSinBetween2Vectors declaration and implementation')
    if any(keys[i:i+len(HEADER)] != HEADER for i in declarations):
        fail('requires the verified four input and two VAR Double parameters')
    body = declarations[1]+len(HEADER)
    end = body+len(BODY)
    if keys[body:end] != BODY:
        fail('requires the proven CosSinBetween2Vectors arithmetic and assignment order')
    types = [tokens[i] for start in declarations for i in range(start,start+len(HEADER)) if keys[i] == 'double']
    state=[i for i in range(len(keys)) if keys[i:i+len(STATE_POINT)]==STATE_POINT]
    if state:
        if len(state)!=2 or not state[0]<boundary<state[1]:
            fail('requires both binary32 StatePoint signatures',G2T_FIX)
        first=state[1]+len(STATE_POINT)
        if keys[first:first+len(STATE_POINT_BODY)]!=STATE_POINT_BODY:
            fail('requires the seven verified StatePoint binary32 operations',G2T_FIX)
        types.extend(tokens[i+STATE_POINT.index('double')] for i in state)
    edits = [(token.start,token.end,'Real') for token in types]
    edits.append((tokens[body].start,tokens[end-1].end,DELEGATE))
    return edits,{token.start for token in types}
