"""Preserve checked address and flag conversions in GOZ-Window Ethernet HAL."""

import hashlib

from .eth_mmio_f767 import AERO_MODULES,G2T_MODULES,MODULES,SHUTTLE_MODULES,TARGET,pin_sources


FIX='goz-window-ether-casts'
SHARED_FIX='goz-f767-ether-casts'
WINDOWS_IP_FIX='goz-f767-windows-ip'
WINDOWS_IP=(10,17,3,15)
CHECKSUM_FIX = 'goz-window-internet-checksum'
OWNER='hal_ethernet'
DRIVER='drv_ethernet'
FRAMES='uetherfun'
FRAMES_SHA='e19d47ba5a2c3bea9c22d24da91a32a2d377ab619447ca678ec33c731a0fbed7'
LEGACY_FRAMES_SHA={
    SHUTTLE_MODULES[DRIVER]:'fc895ccdeefff245d78ae124fd6afc62222aa5188b8dc33699ce49458bcd43ee',
    G2T_MODULES[DRIVER]:'f5d5dbf65c2d57b7680586ff563b59d0b30e26ac49779df714d71b09a40f66eb',
    AERO_MODULES[DRIVER]:'5458b8ed5ca0ac02b065c571d211f35127a017cdd336b0435c5d51aa13bbced8',
}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def lower(tokens):
    keys=[token.text.lower() for token in tokens]
    if keys[:3]!=['unit',OWNER,';']:
        fail('requires the proven HAL_Ethernet unit')
    edits=[]

    def replace(pattern,first,count,replacement,expected=1):
        clause=pattern.split()
        found=[i for i,k in enumerate(keys) if k==clause[0] and keys[i:i+len(clause)]==clause]
        if len(found)!=expected:
            fail(f'requires {expected} original occurrence(s) of {pattern}')
        for start in found:
            left=tokens[start+first]
            right=tokens[start+first+count-1]
            edits.append((left.start,right.end,replacement))

    flags='( heth ^ . instance ^ . dmasr and flag ) = flag'
    replace('result := '+flags+' ;',2,len(flags.split()),'System.LongWord(0)-System.Ord((heth^.Instance^.DMASR and Flag)=Flag)')
    for side,field in (('tx','DMATDLAR'),('rx','DMARDLAR')):
        desc=f'DMA{side}Desc'
        base=f'{desc}Tab'
        size=f'ETH_{side.upper()}_BUF_SIZE'
        expr=f'@{side}Buff^[i*{size}]'
        replace(f'{desc.lower()} ^ . buffer1addr := @ {side}buff ^ [ i * {size.lower()} ] ;',5,8,
                f'System.PtrUInt({expr})')
        next_expr=f'{base} + i + 1'
        next_pattern=f'{base.lower()} + i + 1'
        if side=='tx':
            next_pattern=f'( {next_pattern} )'
        replace(f'{desc.lower()} ^ . buffer2nextdescaddr := {next_pattern} else',
                5,len(next_pattern.split()),f'System.PtrUInt({next_expr})')
        for field_pattern in (f'{desc.lower()} ^ . buffer2nextdescaddr',f'heth ^ . instance ^ . {field.lower()}'):
            pattern=f'{field_pattern} := {base.lower()} ;'
            replace(pattern,len(field_pattern.split())+1,1,f'System.PtrUInt({base})')
    for side,count in (('Tx',2),('Rx',5)):
        head=f'heth ^ . {side.lower()}desc :='
        tail=f'heth ^ . {side.lower()}desc ^ . buffer2nextdescaddr'
        replace(f'{head} {tail}',5,7,f'pETH_DMADescTypeDef(heth^.{side}Desc^.Buffer2NextDescAddr)',count)
    replace('bufcount := framelength / eth_tx_buf_size ;',3,1,' div ')
    replace('if ( framelength mod eth_tx_buf_size ) then',5,1,') <> 0')
    for flag in ('R','T','AIS'):
        pattern=f'if ( __hal_eth_dma_get_flag ( heth , eth_dma_flag_{flag.lower()} ) ) then'
        replace(pattern,8,1,') <> 0')
    for part in ('H','L'):
        base=f'ETH_MAC_ADDR_{part}BASE'
        replace(f'paddr := {base.lower()} + macaddr ;',2,3,f'System.PLongWord({base}+MacAddr)')
    for operator,expr in (('and','not ( syscfg_pmc_mii_rmii_sel )'),('or','heth ^ . init . mediainterface')):
        pattern=f'syscfg_pmc := syscfg_pmc {operator} {expr} ;'
        for position in (0,2):
            replace(pattern,position,1,'System.PLongWord($40013804)^')
    return edits


def lower_mac(tokens, *, legacy=False):
    keys=[token.text.lower() for token in tokens]
    if keys[:3]!=['unit',DRIVER,';']:
        fail('requires the proven Drv_Ethernet unit')
    declaration='ceth_config_ip : tip_addr = ('.split()
    declarations=[i for i,k in enumerate(keys) if k==declaration[0] and keys[i:i+len(declaration)]==declaration]
    if len(declarations)!=1:
        fail('requires exactly one active cEth_Config_IP address')
    first=declarations[0]+len(declaration)
    octets=tokens[first:first+7:2]
    if len(octets)!=4 or keys[first+1:first+7:2]!=[',',',',','] or keys[first+7:first+9]!=[')',';']:
        fail('requires the four literal IPv4 octets')
    values=[]
    for token in octets:
        if token.kind not in ('number','hex'):
            fail('requires integer IPv4 octets')
        value=int(token.text.removeprefix('$').removeprefix('0x'),16 if token.kind=='hex' else 10)
        if not 0<=value<=255:
            fail('requires IPv4 octets in 0..255')
        values.append(value)
    prefix='$de' if legacy else '$0e'
    header=f'ceth_config_mac : tmac_addr = ( {prefix} , $ad ,'.split()
    matches=[i for i,k in enumerate(keys) if k==header[0] and keys[i:i+len(header)]==header]
    if len(matches)!=1:
        fail('requires the original derived cEth_Config_MAC')
    start=matches[0]+len(header)
    indexes=' , '.join(f'ceth_config_ip [ {i} ]' for i in range(4)).split()+[')', ';']
    if keys[start:start+len(indexes)]!=indexes:
        fail('requires MAC to contain the four configured IP octets in order')
    return [(tokens[start+5*i].start,tokens[start+5*i+3].end,str(value)) for i,value in enumerate(values)]


def lower_driver(tokens, *, legacy=False):
    edits=lower_mac(tokens,legacy=legacy)
    keys=[token.text.lower() for token in tokens]
    boundary=keys.index('implementation')
    edits.append((tokens[boundary].start,tokens[boundary].start,'{$GOTO ON} '))

    def replace(pattern,first,count,replacement,expected=1):
        clause=pattern.split()
        found=[i for i,k in enumerate(keys) if k==clause[0] and keys[i:i+len(clause)]==clause]
        if len(found)!=expected:
            fail(f'requires {expected} original occurrence(s) of {pattern}')
        for start in found:
            left=tokens[start+first]
            right=tokens[start+first+count-1]
            edits.append((left.start,right.end,replacement))

    case_labels={keys[i] for i in range(boundary+1,len(keys)-1) if keys[i+1]==':'}
    for i in range(3,boundary-5):
        if (keys[i] in case_labels and keys[i+1]==':' and keys[i+2] in ('byte','word','dword')
                and keys[i+3]=='=' and tokens[i+4].kind in ('hex','number') and keys[i+5]==';'):
            cast={'byte':'System.Byte','word':'System.Word','dword':'System.LongWord'}[keys[i+2]]
            edits.extend(((tokens[i+1].start,tokens[i+2].end,''),
                          (tokens[i+4].start,tokens[i+4].start,cast+'('),
                          (tokens[i+4].end,tokens[i+4].end,')')))

    for name in ('handle . txdesc ^ . buffer1addr','dmatxdesc ^ . buffer1addr',
                 'handle . rxframeinfos . buffer','dmarxdesc ^ . buffer1addr'):
        pattern='pbuf := '+name+' ;'
        text=''.join(name.split())
        replace(pattern,2,len(name.split()),f'System.PByte({text})')
    replace('dmarxdesc := dmarxdesc ^ . buffer2nextdescaddr ;',2,4,
            'pETH_DMADescTypeDef(dmarxdesc^.Buffer2NextDescAddr)',2)
    replace('getbyte ( @ pkt ^ . buf [ 54 + i ] , opts ^ . windowscale ) ;',
            13,4,'System.PByte(@Opts^.WindowScale)^')
    replace('move ( myip , @ pkts . snd . buf [ 282 + 23 ] , 4 ) ;',2,1,'System.PByte(MyIP)')
    replace('procedure send_arp_for ( var ip_addr : tip_addr ) ;',3,1,'constref',2)
    replace('function issame_ip ( var a , b : tip_addr ) : boolean ;',3,1,'constref')
    replace('function issame_mac ( var a , b : tmac_addr ) : boolean ;',3,1,'constref',2)
    replace('isbootstrap : boolean ; state : boolean ; yourip : tip_addr ;',6,1,'DWord')
    replace('ether_udp ( @ pkts . wipv4 . srcip , @ pkts . wudp . srcport , @ pkts . rcv . len , pkts , payload )',
            9,13,'Pkts.wUDP.SrcPort, System.Word(Pkts.Rcv.Len)')
    return edits


def lower_frames(tokens, *, legacy=False):
    keys=[token.text.lower() for token in tokens]
    destination='sendrec . head' if legacy else 'head'
    needle=f'while {destination} [ i ] do begin'.split()
    if keys[:3]!=['unit',FRAMES,';']:
        fail('requires the proven uEtherFun unit')
    guards=[i for i,k in enumerate(keys) if k=='while' and keys[i:i+len(needle)]==needle]
    if len(guards)!=2:
        fail('requires the two NUL-terminated packet header loops')
    return [(tokens[i+len(needle)-3].end,tokens[i+len(needle)-3].end,' <> 0') for i in guards]


def plan_driver_checksum(inputs,texts,driver,edits,applied,*,streaming=False,fix=FIX):
    source=next(text for path,text in zip(inputs,texts) if str(path)==driver)
    path=next(path for path in inputs if str(path)==driver)
    old='var buffer : array[0..1024] of byte'
    if source.count(old)!=1:
        fail('requires the original checksum byte buffer')
    start=source.index(old)
    edits.setdefault(path,[]).append((start,start+len(old),'buffer : ^Byte'.ljust(len(old))))
    applied.append({'id':fix,'version':1,'stage':'before-preprocess','source':driver,
                    'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                    'behavior':'Retain the checksum address argument and its explicit byte count'})
    if streaming:
        from .fixes import fixed_width_edit

        body = source.index('\n var',start+len(old))+1
        fold = source.index('      while crc shr 16 <> 0 do',body)
        lines = (
            ' var', 'crc,pairs:dword;', '    p:^byte;', 'begin', 'crc:=sum;', 'p:=buffer;',
            'pairs:=sz shr 1;', 'if pairs<>0', 'then repeat crc:=crc+(p^ shl 8);',
            'crc:=crc+p[1];', 'inc(p,2); dec(pairs);', 'until', 'pairs=0;',
            'if Odd(sz)', 'then crc:=crc+(p^ shl 8);',
        )
        edits[path].append(fixed_width_edit(source,body,fold,lines))
        applied.append({'id':CHECKSUM_FIX,'version':1,'stage':'before-preprocess','source':driver,
                        'sha256':MODULES[DRIVER],
                        'behavior':'Use a byte cursor and a full-width pair counter, preserving the Internet checksum reads'})


def plan(inputs,texts):
    found=pin_sources(inputs,texts,{OWNER:MODULES[OWNER],DRIVER:MODULES[DRIVER],FRAMES:FRAMES_SHA},fail)
    from .frontend import tokenize
    source=next(text for path,text in zip(inputs,texts) if str(path)==found[OWNER])
    lower([token for token in tokenize(source) if token.kind not in ('comment','space')])
    return {'id':FIX,'version':1,'stage':'frontend','source':found[OWNER],'sha256':MODULES[OWNER],
            'requirements':{found[DRIVER]:MODULES[DRIVER],found[FRAMES]:FRAMES_SHA},
            'behavior':'Retain DMA address words, descriptor pointers, flag widths, RMII selection and the configured MAC'}


def plan_shared(inputs,texts):
    digests={hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs if path.stem.casefold()==DRIVER}
    variants=[modules for modules in (SHUTTLE_MODULES,G2T_MODULES,AERO_MODULES) if modules[DRIVER] in digests]
    if len(variants)!=1:
        fail('requires a known F767 Ethernet driver')
    modules,=variants
    frames_sha=LEGACY_FRAMES_SHA[modules[DRIVER]]
    found=pin_sources(inputs,texts,{OWNER:modules[OWNER],DRIVER:modules[DRIVER],FRAMES:frames_sha},fail)
    from .frontend import tokenize
    source=next(text for path,text in zip(inputs,texts) if str(path)==found[OWNER])
    lower([token for token in tokenize(source) if token.kind not in ('comment','space')])
    return {'id':SHARED_FIX,'version':1,'stage':'frontend','source':found[OWNER],'sha256':modules[OWNER],
            'requirements':{found[DRIVER]:modules[DRIVER],found[FRAMES]:frames_sha},
            'behavior':'Retain shared F767 Ethernet registers, descriptor pointers and configured MAC'}


def source_for_target(applied,target):
    selected=next((row for row in applied if row['id'] in (FIX,SHARED_FIX) and row['stage']=='frontend'),None)
    if selected is None:
        return {}
    if target!=TARGET:
        fail(f'requires {TARGET}')
    roles={MODULES[DRIVER]:'driver',FRAMES_SHA:'frames',
           **{sha:'legacy-driver' for sha in LEGACY_FRAMES_SHA},
           **{sha:'legacy-frames' for sha in LEGACY_FRAMES_SHA.values()}}
    return {selected['source']:'hal',**{path:roles[digest] for path,digest in selected['requirements'].items()}}




def plan_windows_ip(cast_fix,inputs,texts,edits):
    from .frontend import tokenize

    driver,=(path for path in cast_fix['requirements'] if path.lower().endswith('drv_ethernet.mpas'))
    sha=cast_fix['requirements'][driver]
    path,= (path for path in inputs if str(path)==driver)
    source=next(text for item,text in zip(inputs,texts) if item==path)
    tokens=[token for token in tokenize(source,driver) if token.kind not in ('comment','space')]
    third_octet, expected = {
        SHUTTLE_MODULES[DRIVER]: (99, 1),
        G2T_MODULES[DRIVER]: (99, 2),
        AERO_MODULES[DRIVER]: (0, 1),
    }[sha]
    pattern=f'ceth_config_ip : tip_addr = ( 192 , 168 , {third_octet} , 20 ) ;'.split()
    keys=[token.text.lower() for token in tokens]
    sites=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
    if len(sites)!=expected:
        fail(f'requires the expected archived 192.168.{third_octet}.20 declarations')
    additions=[]
    for i in sites:
        for index,octet in enumerate(WINDOWS_IP):
            token=tokens[i+pattern.index('192')+2*index]
            additions.append((token.start,token.end,str(octet).ljust(token.end-token.start)))
    edits.setdefault(path,[]).extend(additions)
    return {'id':WINDOWS_IP_FIX,'stage':'before-preprocess','version':1,'source':driver,'sha256':sha,
            'ipv4':'.'.join(map(str,WINDOWS_IP)),'prefixLength':24,
            'behavior':'Select the board IPv4 on the current Windows bench subnet'}
