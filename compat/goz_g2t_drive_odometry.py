"""Import the four archived GOZ-G2T odometry interrupt handlers."""

from .eth_mmio_f767 import pin_sources

FIX='goz-g2t-drive-odometry'
SOURCE='udrivefunsew'
SHA='cf50addd3ff901a0bbcecdddcc2d800c7b89eaee05dfcef7c40fbbdf6f13c3a9'
ILON='uilonmodel'
ILON_SHA='b77697d90b5f67a2e6fa47e2f45d470baafc7f1819004989fcc3d42f78cdbd91'
TRACK='utrack'
TRACK_SHA='236c4631f361266d9ba295d92ca280d935312090a295f5f7d684c4b48b3f5a65'
REAL_MODULES=(ILON,TRACK)
TIMERS=((1,0,0x40010000),(8,2,0x40010400),(3,1,0x40000400),(4,3,0x40000800))


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs,texts):
    selected=pin_sources(inputs,texts,{SOURCE:SHA,ILON:ILON_SHA,TRACK:TRACK_SHA},fail)
    return {'id':FIX,'stage':'frontend','source':selected[SOURCE],'modules':selected,'version':1,'sha256':SHA,
            'behavior':'Retain the four timer update flags, encoder samples and stop-bit stores'}


def edits_for(tokens):
    keys=[token.text.lower() for token in tokens]

    def position(pattern):
        found=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(found)!=1:
            fail('requires a single matching odometry token sequence')
        return found[0]

    edits=[]
    for timer,index,base in TIMERS:
        status=f'System.PLongWord(${base+0x10:08X})^'
        count=f'System.PLongWord(${base+0x24:08X})^'
        pattern=f'if tim{timer}_sr . b0 then begin odominer ( arwheel [ {index} ] , tim{timer}_cnt . 6 ) ; tim{timer}_sr . b0 := 0 ; end ;'.split()
        i=position(pattern)
        edits.extend([
            (tokens[i+1].start,tokens[i+3].end,f'({status} and 1) <> 0'),
            (tokens[i+13].start,tokens[i+15].end,f'({count} and ${1<<6:X}) <> 0'),
            (tokens[i+18].start,tokens[i+22].end,f'{status} := {status} and not System.LongWord(1)'),
        ])
    for name in ('outprog','outuser'):
        for index in (5,13,21,29):
            start=position(f'{name} . {index} := 0 ;'.split())
            value=f'uPerf.{tokens[start].text}'
            edits.append((tokens[start].start,tokens[start+4].end,
                          f'{value} := {value} and not System.LongWord(${1<<index:08X})'))
    for stream,address in ((3,0x40026058),(4,0x40026070)):
        start=position(f'dma1_s{stream}cr . en = 0'.split())
        edits.append((tokens[start].start,tokens[start+2].end,
                      f'(System.PLongWord(${address:08X})^ and 1)'))
    return edits


def ilon_edits(tokens):
    keys=[token.text.lower() for token in tokens]

    def position(pattern):
        found=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(found)!=1:
            fail('requires a single matching Ilon model token sequence')
        return found[0]

    edits=[]
    for index in range(4):
        x='- ' if index in (1,2) else ''
        y='- ' if index in (2,3) else ''
        fi='- ' if index in (1,2) else ''
        side='left' if index in (0,2) else 'right'
        prefix=f'with arwheel [ {index} ] do'.split()
        body=(f'begin w := vwx ; h := vhy ; x := {x}vwx / 2 ; y := {y}vhy / 2 ; tip := cilonwheel{side} ; '
              f'dx := vdstep ; dy := - vdstep * tip ; dfi := {fi}vdstep / ( ( vwx + vhy ) / 2.0 ) ; end ;').split()
        at=position(prefix+body)
        edits.append((tokens[at].start,tokens[at+len(prefix)-1].end,''))
        for offset,key in enumerate(body):
            if key not in ('w','h','x','y','tip','dx','dy','dfi'):
                continue
            token=tokens[at+len(prefix)+offset]
            edits.append((token.start,token.start,f'arWheel[{index}].'))
    for channel,value in ((15,'VSpeedX'),(16,'VSpeedY'),(17,'VOmegaFi')):
        pattern=f'pgadddata ( {channel} , {value.lower()} * 1000 ) ;'.split()
        at=position(pattern)
        expr=f'System.SmallInt(APCGozWindowReal.LegacyF32ToInt32({value}*Real(1000)))'
        edits.append((tokens[at+4].start,tokens[at+6].end,expr))
    for drive,wheel in enumerate((3,2,0,1),start=1):
        pattern=f'aruzparam [ {drive} ] . setpointspeed := arwheel [ {wheel} ] . v0 * cmetrpersec ;'.split()
        at=position(pattern)
        # Archive $0800274C contains the binary32 factor $46C11328.
        expr=(f'System.SmallInt(APCGozWindowReal.LegacyF32ToInt32('
              f'arWheel[{wheel}].V0*Real(24713.578125)))')
        edits.append((tokens[at+7].start,tokens[at+len(pattern)-2].end,expr))
    return edits


def track_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    local='function addtrack ( var str : string ) : word ; var er : short ; s : dword ; index : word ; begin'.split()
    cursors=[i+local.index('dword') for i in range(len(keys)) if keys[i:i+len(local)]==local]
    if len(cursors)!=1 or keys[cursors[0]]!='dword':
        fail('requires a single AddTrack cursor with the archived storage declaration')
    cursor=tokens[cursors[0]]
    edits=[(cursor.start,cursor.end,'Word')]
    values=(
        (6,'TrSt.DistP0ToFinish','*','1000',1), (7,'TrSt.DistP0ToStart','*','1000',1),
        (8,'kspeed','*','1000',1), (9,'kSzam','*','1000',1), (10,'pot','*','1000',1),
        (11,'LastK','*','1000',2), (12,'LastKo','*','1000',2), (13,'LastK','*','1000',2),
        (14,'speedVzad','*','1000',2),
        (6,'Pt_FiFin','/','deg',1), (7,'Pt_FiStr','/','deg',1), (8,'Pt_FiFinInit0','/','deg',1),
    )
    for channel,value,operator,scale,count in values:
        pattern=f'pgadddata ( {channel} , {value.lower().replace("."," . ")} {operator} {scale} ) ;'.split()
        starts=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(starts)!=count:
            fail('requires all 16 archived track telemetry conversions')
        code=f'System.SmallInt(APCGozWindowReal.LegacyF32ToInt32({value} {operator} Real({scale})))'
        edits.extend((tokens[i+4].start,tokens[i+len(pattern)-3].end,code) for i in starts)
    return edits


def apply_project(prepared,inputs,applied,target,layout):
    selected=next((fix for fix in applied if fix['id']==FIX),None)
    if selected is None:
        return prepared
    if target!='STM32F767ZI' or layout!='goz-g2t':
        fail('requires the measured STM32F767ZI GOZ-G2T profile')
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    updated=prepared.copy()
    for module, transform in ((SOURCE,edits_for),(ILON,ilon_edits),(TRACK,track_edits)):
        path=selected['modules'][module]
        index,=(i for i,item in enumerate(inputs) if str(item)==path)
        source,mapping=prepared[index]
        tokens=[token for token in tokenize(source,path) if token.kind not in ('comment','space')]
        updated[index]=replace_mapped_text(mapping,transform(tokens))
    return updated
