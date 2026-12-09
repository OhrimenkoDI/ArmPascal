"""Preserve the measured binary32 SetSpeedLRIlon in the pinned drive unit."""
from .eth_mmio_f767 import pin_sources


FIX = 'goz-shuttle-drive-real'
TARGET = 'STM32F767ZI'
SOURCE = 'udrivefunmit'
DIGEST = '199752272618c4969fbf2434dfeeddbc4d48be4f4f7e06b42e900ed6c9a4bbc6'
HEADER = 'procedure setspeedlrilon ( vspeedx , vspeedy , vomegafi : double ) ;'.split()
BODY = ('var setspeedleft , setspeedright : real ; begin '
        'setspeedleft := ( vspeedx - ctelbasemove * vomegafi * mainvar . directionmotion . cosang '
        '/ 2.0 ) * mainvar . directionmotion . cosang ; '
        'setspeedright := ( vspeedx + ctelbasemove * vomegafi * mainvar . directionmotion . cosang '
        '/ 2.0 ) * mainvar . directionmotion . cosang ; '
        'setspeedlr ( srdl , setspeedleft , srdr , setspeedright ) ; end ;').split()
SINK = ('procedure setspeedlr ( var lsrd : tspeedrampdata ; vspeedl : real ; '
        'var rsrd : tspeedrampdata ; vspeedr : real ) ;').split()


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs,texts):
    selected = pin_sources(inputs,texts,{SOURCE:DIGEST},fail)
    return {'id':FIX,'stage':'frontend','version':1,'source':selected[SOURCE],'sha256':DIGEST,
            'behavior':'Use measured Real32 parameters and constants in SetSpeedLRIlon'}


def source_for_target(applied,target,fpu):
    selected = next((row for row in applied if row['id']==FIX),None)
    if selected is None:
        return None
    if target!=TARGET or fpu!='VFPV3_D16':
        fail('requires STM32F767ZI with its verified hardware FPU')
    return selected['source']


def lower(tokens,selected):
    if not selected:
        return [], set()
    keys = [token.text.casefold() for token in tokens]
    if keys[:3]!=['unit',SOURCE,';'] or 'implementation' not in keys:
        fail('requires the verified uDriveFunMit unit')
    boundary = keys.index('implementation')
    headers = [i-1 for i,key in enumerate(keys) if key=='setspeedlrilon' and i and keys[i-1]=='procedure']
    if (len(headers)!=2 or not headers[0]<boundary<headers[1]
            or any(keys[i:i+len(HEADER)]!=HEADER for i in headers)):
        fail('requires the exact declaration and implementation Double parameters')
    body = headers[1]+len(HEADER)
    if keys[body:body+len(BODY)]!=BODY:
        fail('requires the measured binary32 formula and call order')
    literal = 'ctelbasemove = 0.679 ;'.split()
    constants = [i for i in range(boundary) if keys[i:i+len(literal)]==literal]
    sinks = [i-1 for i,key in enumerate(keys) if key=='setspeedlr' and i and keys[i-1]=='procedure']
    if len(constants)!=1 or len(sinks)!=2 or any(keys[i:i+len(SINK)]!=SINK for i in sinks):
        fail('requires the verified base constant and SetSpeedLR Real inputs')
    positions = [start+HEADER.index('double') for start in headers]
    if positions != [i for i,key in enumerate(keys) if key=='double']:
        fail('found a Double use outside the two verified headers')
    types = [tokens[i] for i in positions]
    edits = [(token.start,token.end,'Real') for token in types]
    for i in range(body,body+len(BODY)):
        if keys[i] in ('ctelbasemove','2.0'):
            token = tokens[i]
            edits.append((token.start,token.end,f'Real({token.text})'))
    return edits,{token.start for token in types}
