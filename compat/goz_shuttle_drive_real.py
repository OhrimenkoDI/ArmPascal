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
    speed_limit='climspeed : dword = cmaxspeed * cmaxspeed / ( 2.0 * cstepmove * cmaxaccel ) ;'.split()
    declarations=[i for i in range(boundary) if keys[i]=='climspeed']
    for i in declarations:
        if keys[i:i+len(speed_limit)]!=speed_limit:
            fail('requires the measured compile-time speed limit formula')
        edits.append((tokens[i+4].start,tokens[i+len(speed_limit)-2].end,'8821'))
    for i in range(body,body+len(BODY)):
        if keys[i] in ('ctelbasemove','2.0'):
            token = tokens[i]
            edits.append((token.start,token.end,f'Real({token.text})'))
    if declarations:
        edits.extend(native_ramp_edits(tokens,keys))
    return edits,{token.start for token in types}



def native_ramp_edits(tokens,keys):
    conversions={
        'new_step_delay':('new_step_delay',1),
        'srd . vmod':('srd.vmod',3),
        'cimpmetrlift * vdist':('System.Single(cImpMetrLIFT)*vdist',1),
        'cimpmetrmove * vdist':('System.Single(cImpMetrMOVE)*vdist',1),
        'vspeed * vspeed / ( 2.0 * csteplift * vaccel )':
            ('(vspeed*vspeed)/(System.Single(2.0*cStepLIFT)*vaccel)',1),
        'vspeed * vspeed / ( 2.0 * cstepmove * vaccel )':
            ('(vspeed*vspeed)/(System.Single(2.0*cStepMOVE)*vaccel)',1),
        'srd . vstep * vdecel / ( vaccel + vdecel )':
            ('System.Single(System.LongInt(srd.vstep))*vdecel/(vaccel+vdecel)',1),
        'vaccel / vdecel * srd . max_s_lim':('(vaccel/vdecel)*System.Single(srd.max_s_lim)',1),
    }
    edits=[]
    for expression,(code,count) in conversions.items():
        pattern=f'dword ( {expression} )'.split()
        sites=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(sites)!=count:
            fail('requires a verified binary32 to DWord conversion')
        for i in sites:
            edits.append((tokens[i].start,tokens[i+len(pattern)-1].end,
                          f'APCGozWindowReal.LegacyF32ToUInt32({code})'))
    for axis,index in (('x',0),('y',1)):
        smoothing=f'rang{axis} := 0.95 * rang{axis} + 0.05 * adxl [ {index} ] ;'.split()
        assignment=f'mainvar . ang{axis} := rang{axis} ;'.split()
        smooth=[i for i in range(len(keys)) if keys[i:i+len(smoothing)]==smoothing]
        publish=[i for i in range(len(keys)) if keys[i:i+len(assignment)]==assignment]
        if len(smooth)!=1 or len(publish)!=1:
            fail('requires the verified binary32 accelerometer filter')
        i,=smooth
        j,=publish
        code=f'System.Single(0.95)*rAng{axis}+System.Single(0.05)*System.Single(ADXL[{index}])'
        edits.append((tokens[i+2].start,tokens[i+len(smoothing)-2].end,code))
        edits.append((tokens[j+4].start,tokens[j+4].end,
                      f'System.SmallInt(APCGozWindowReal.LegacyF32ToInt32(rAng{axis}))'))
    for tick in ('0000','1000'):
        expression=f'( divr = {tick} ) and ( dma1_s3cr . en = 0 ) and ( dma1_s4cr . en = 0 )'.split()
        sites=[i for i in range(len(keys)) if keys[i:i+len(expression)]==expression]
        if len(sites)!=1:
            fail('requires the exact DMA idle test before EEPROM or accelerometer access')
        i,=sites
        code=(f'(System.Ord(Divr = {tick}) and (1 xor (APCEEPROM_DMA1_S3CR and 1)) '
              'and (1 xor (APCEEPROM_DMA1_S4CR and 1))) <> 0')
        edits.append((tokens[i].start,tokens[i+len(expression)-1].end,code))
    return edits
