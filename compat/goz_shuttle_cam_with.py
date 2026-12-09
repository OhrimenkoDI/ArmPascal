"""Resolve the two imported TCP connection records initialized by GOZ-Shuttle."""

from .eth_mmio_f767 import pin_sources

FIX='goz-shuttle-cam-with'
G2T_FIX='goz-g2t-cam-with'
MODULES={
    'unavicam':'c6816784aaf82a09867f2a517a8fe2ce3b412ce4b9c51637699603c273485e42',
    'drv_ethernet':'131af4982b50cb1d75fe7467e4b59c97e312eb0cf4a84e423068102c3b7584bb',
}


G2T_MODULES={
    'unavicam':'a8319287121699d93d760e51b10b1017070f76a7c96de17ba36c569f4464986a',
    'drv_ethernet':'1891759acbbed3728dfc75fea7090d45021fe0b1fd520486665d4fda3397de47',
}


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs,sources,*,fix=FIX):
    expected=G2T_MODULES if fix==G2T_FIX else MODULES
    pinned=pin_sources(inputs,sources,expected,fail)
    return {'id':fix,'stage':'frontend','version':1,'source':pinned['unavicam'],
            'modules':pinned,'sha256':expected['unavicam'],
            'behavior':'Qualify the twelve initializers of each verified camera connection record'}


def apply_project(prepared,inputs,applied,target):
    selected=next((fix for fix in applied if fix['id'] in (FIX,G2T_FIX)),None)
    if selected is None:
        return prepared
    if target!='STM32F767ZI':
        fail('requires STM32F767ZI')
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    index=next(i for i,path in enumerate(inputs) if str(path)==selected['source'])
    source,mapping=prepared[index]
    tokens=[token for token in tokenize(source,selected['source']) if token.kind not in ('comment','space')]
    keys=[token.text.lower() for token in tokens]
    positions=[i for i,key in enumerate(keys) if key=='with']
    if len(positions)!=2 or ['drv_ethernet',','] not in [keys[i:i+2] for i in range(len(keys)-1)]:
        fail('requires the two camera blocks and their imported connection owner')
    ids=[i for i in range(positions[0]) if keys[i]=='id']
    if (not ids or 'camtextid' in keys or keys[ids[0]:ids[0]+7]!=['id',':','string','[','10',']',';']
            or any(keys[i-1]=='.' for i in ids)):
        fail('requires a separate unshadowed name for the camera text buffer')
    edits=[(tokens[i].start,tokens[i].end,'CamTextID') for i in ids]
    for start,camera,sequence in zip(positions,('front','back'),('55555','66666')):
        connection=f'eth_connect_cam{camera}'
        if keys[start:start+4]!=['with',connection,'do','begin']:
            fail(f'requires the exact {connection} connection block')
        edits.append((tokens[start].start,tokens[start+2].end,''))
        assignments=(
            'state := ctcp_state_none ;', 'time0 := 10 * 50 ;', 'id := 0 ;',
            'remotemak := ceth_mac_zero ;', f'remoteip := ccam{camera}ip ;',
            f'remoteport := ccam{camera}port ;', 'localmak := ceth_config_mac ;',
            'localip := ceth_config_ip ;', f'localport := ccam{camera}localport0 ;',
            f'sequence := {sequence} ;', 'acknowle := 0 ;', 'idintif := 0x2000 ;',
        )
        cursor=start+4
        for assignment in assignments:
            expected=assignment.split()
            if keys[cursor:cursor+len(expected)]!=expected:
                fail(f'requires the exact {connection} field order and initializer')
            edits.append((tokens[cursor].start,tokens[cursor].start,tokens[start+1].text+'.'))
            cursor+=len(expected)
        if keys[cursor:cursor+2]!=['end',';']:
            fail(f'requires the complete {connection} block')
    declarations='procedure testconnectcam ; begin'.split()
    header=[i for i in range(len(keys)) if keys[i:i+len(declarations)]==declarations]
    names={'apccamtimeout','apccammacready'}
    if len(header)!=1 or names.intersection(keys):
        fail('requires a separate unshadowed name for the camera guard temporaries')
    begin=tokens[header[0]+3]
    edits.append((begin.start,begin.start,'var APCCamTimeout: Boolean; APCCamMacReady: Byte; '))
    cameras=('Front','Back') if selected['id']==G2T_FIX else ('Front',)
    for camera in cameras:
        connection=f'Eth_Connect_Cam{camera}'
        status=f'sCam{camera}MAKisOk'
        condition=f'if ( {connection.lower()} . time0 = 0 ) and ( not {status.lower()} ) then'.split()
        guard=[i for i in range(len(keys)) if keys[i:i+len(condition)]==condition]
        if len(guard)!=1 or header[0]>=guard[0]:
            fail(f'requires a single {camera} camera timer and MAC status condition')
        start,=guard
        code=(f'APCCamTimeout := {connection}.Time0 = 0; '
              f'APCCamMacReady := {status}; '
              'if APCCamTimeout and (APCCamMacReady = 0)')
        edits.append((tokens[start].start,tokens[start+len(condition)-2].end,code))
    codes=[i+4 for i in range(len(keys)-4)
           if keys[i:i+3]==['cam','.','codelin'] and keys[i+3] in (':=','=')]
    if [tokens[i].text for i in codes]!=["'?'","'L'","'B'","'L'","'B'"]:
        fail('requires the five measured byte code uses')
    edits.extend((tokens[i].start,tokens[i].end,str(ord(tokens[i].text[1]))) for i in codes)
    updated=prepared.copy()
    updated[index]=replace_mapped_text(mapping,edits)
    return updated


def findcamhouse_optimization_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    body='function findcamhouse ( var cam : tgls621 ; stat : byte ) : boolean ; begin'.split()
    ending='result := true ; end ; procedure caminit ; begin'.split()
    starts=[i for i in range(len(keys)) if keys[i:i+len(body)]==body]
    stops=[i+5 for i in range(len(keys)) if keys[i:i+len(ending)]==ending]
    if len(starts)!=1 or len(stops)!=1 or starts[0]>=stops[0]:
        fail('requires the complete FindCamHouse to disable the crashing FPC optimization')
    start=tokens[starts[0]].start
    end=tokens[stops[0]].start
    return [(start,start,'{$PUSH}{$OPTIMIZATION NOCSE} '), (end,end,'{$POP} ')]
