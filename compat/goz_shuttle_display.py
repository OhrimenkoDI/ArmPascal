"""Pin the display string array and legacy CP1251 conversion in GOZ-Shuttle."""

from .eth_mmio_f767 import pin_sources


FIX='goz-shuttle-display'
TARGET='STM32F767ZI'
DIGEST='aca11cf36a8145b40090d144f827afdcd5cf61f647d5872e6bab255344f81c91'
STRING_ARRAYS={('tdisplaydata','text30'):(1,6,30)}
CYRILLIC="if text30 [ i ] >= '\u0410' then dc := byte ( '\u0410' ) - 0xb0 else dc := 0 ;".lower().split()


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs,sources):
    modules={'umitsubishi':DIGEST,
             'utranslate':'2bd2b97ba9ddc19061c6777ec5597a71a9f6807c241e038b37fc9da13bff34ce',
             'umaincycle':'8be242abeccd0d183ab3015bf1ad9fc2a3358059c56f794a7c4f2cf03299b82e'}
    pinned=pin_sources(inputs,sources,modules,fail)
    return {'id':FIX,'stage':'frontend','version':1,'source':pinned['umitsubishi'],'sha256':DIGEST,'modules':pinned,
            'behavior':'Preserve the display record layout and the measured CP1251 byte conversion'}


def source_for_target(applied,target,dtcm_layout):
    selected=next((fix for fix in applied if fix['id']==FIX),None)
    if selected is None:
        return None
    if target!=TARGET or dtcm_layout!='goz-shuttle':
        fail(f'requires {TARGET} and the verified GOZ-Shuttle DTCM profile')
    return selected['modules']


def lower_literals(tokens):
    keys=[t.text.lower() for t in tokens]
    sections=[i for i in range(len(keys)) if keys[i:i+len(CYRILLIC)]==CYRILLIC]
    if keys[:1]!=['unit'] or keys[1:2] not in (['umitsubishi'],['umonitor']) or len(sections)!=1:
        fail('requires the exact CP1251 display byte conversion')
    start,=sections
    literals=[token for token in tokens[start:start+len(CYRILLIC)] if token.kind=='literal']
    if [token.text for token in literals]!=["'\u0410'","'\u0410'"]:
        fail('requires both occurrences of the measured byte')
    equals = [i+6 for i in range(len(keys)) if keys[i:i+8]==['akbstr','^','[','0',']',':=',"'='",';']]
    if len(equals)!=1:
        fail('requires the single verified AKB prefix byte')
    prefix=tokens[equals[0]]
    edits=[(token.start,token.end,'System.Byte($C0)') for token in literals]
    return edits+[(prefix.start,prefix.end,'System.Byte(61)')], {prefix.start,*(token.start for token in literals)}


def prepare_project(prepared,inputs,applied):
    selected=next((fix for fix in applied if fix['id']==FIX),None)
    if selected is None:
        return prepared
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    index=next(i for i,path in enumerate(inputs) if str(path)==selected['source'])
    source,mapping=prepared[index]
    tokens=[token for token in tokenize(source,selected['source']) if token.kind not in ('comment','space')]
    keys=[token.text.lower() for token in tokens]
    header='procedure setmotspeed ( var res : string [ 14 ] ; dist : word ) ;'.split()
    body=('var output : string [ 4 ] ; begin res := crods3setmotspeed ; '
          'wordtohex ( dist , output ) ; res [ 7 ] := output [ 0 ] ; '
          'res [ 8 ] := output [ 1 ] ; res [ 9 ] := output [ 2 ] ; '
          'res [ 10 ] := output [ 3 ] ; calcrcforbufdata ( res , 11 ) ; end ;').split()
    positions=[i for i in range(len(keys)) if keys[i:i+len(header)]==header]
    if len(positions)!=2 or {'rsp','digits'}.intersection(keys):
        fail('requires a separate unshadowed name for the 14-byte speed string')
    declaration,implementation=positions
    if keys[implementation+len(header):implementation+len(header)+len(body)]!=body:
        fail('requires the exact speed string writes and checksum call')
    renames=[token for token in tokens[implementation:implementation+len(header)+len(body)]
             if token.text.lower() in ('res','output')]+[tokens[declaration+header.index('res')]]
    for token in renames:
        name='rsp' if token.text.lower()=='res' else 'digits'
        source=source[:token.start]+name+source[token.end:]
    result=prepared.copy()
    edits=(message_table_edits(tokens)+battery_storage_edits(tokens)+command_byte_edits(tokens)
           +response_record_edits(tokens)+response_condition_edits(tokens)+uart_status_edits(tokens)+frame_parameter_edits(tokens))
    result[index]=replace_mapped_text({**mapping,'text':source},edits)
    return result


def message_table_edits(tokens, *, row_count=16):
    keys=[token.text.lower() for token in tokens]
    header=f'cmessage : array [ 0 .. {row_count-1} ] of string [ 30 ] = ('.split()
    starts=[i for i in range(len(keys)) if keys[i:i+len(header)]==header]
    if len(starts)!=1:
        fail(f'requires a single pinned {row_count}-entry display message table')
    start,=starts
    entry=start+len(header)
    terminal=entry+2*row_count-1
    if keys[terminal:terminal+2]!=[')',';'] or any(keys[i]!=',' for i in range(entry+1,terminal,2)):
        fail(f'requires {row_count} literal entries separated by commas')
    pattern=['distsettextcolor','(','i',',',"' '",',','0',')']
    blank_uses=[i+4 for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
    if len(blank_uses)!=1 or 'apcdisplayblank' in keys:
        fail('requires a single use of the blank display row')
    blank=tokens[blank_uses[0]]
    element=tokens[start+header.index('string')]
    edits=[(element.start,tokens[start+len(header)-3].end,'array[0..30] of System.Byte'),
           (tokens[start].start,tokens[start].start,'APCDisplayBlank: array[0..1] of System.Byte = (32,0); '),
           (blank.start,blank.end,'APCDisplayBlank')]
    for item in tokens[entry:terminal:2]:
        if item.kind!='literal' or "'" in item.text[1:-1]:
            fail('requires a simple CP1251 literal in each display row')
        data=item.text[1:-1].encode('cp1251')
        if len(data)>30 or 0 in data:
            fail('requires a terminated message within the measured row width')
        edits.append((item.start,item.end,'('+','.join(map(str,data.ljust(31,b'\0')))+')'))
    return edits


def readonly_text_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    header='procedure distsettextcolor ( n : byte ; var text : string ; cl : word ) ;'.split()
    body=('begin if n < 1 then exit ; if n > 6 then exit ; displaydata . text30 [ n ] := text ; '
          'displaydata . color [ n ] := cl ; end ;').split()
    declarations=[i for i in range(len(keys)) if keys[i:i+len(header)]==header]
    if len(declarations)!=1:
        fail('requires the exact local display text procedure')
    start,=declarations
    implementation=start+len(header)
    if keys[implementation:implementation+len(body)]!=body:
        fail('requires that the display text procedure only reads its input string')
    calls=['distsettextcolor ( i , cmessage [ armes [ i ] ] , 0 )'.split(),
           'distsettextcolor ( i , apcdisplayblank , 0 )'.split()]
    references=[i for i,key in enumerate(keys) if key=='distsettextcolor' and i!=start+1]
    if len(references)!=len(calls) or any(keys[i:i+len(call)]!=call for i,call in zip(references,calls)):
        fail('requires only the bounded read-only display text arguments')
    token=tokens[start+header.index('var')]
    return [(token.start,token.end,'const')]



def battery_storage_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    declaration='akbstr : ^ string [ 30 ] ;'.split()
    starts=[i for i in range(len(keys)) if keys[i:i+len(declaration)]==declaration]
    if len(starts)!=1 or 'tapcakbline' in keys:
        fail('requires the exact AKB string pointer and an unused byte-array type name')
    start,=starts
    storage='mitbuf : array [ 0 .. cmaxmitbuf ] of byte ;'.split()
    length='cmaxmitbuf = 30 ;'.split()
    if any(sum(keys[i:i+len(pattern)]==pattern for i in range(len(keys)))!=1 for pattern in (storage,length)):
        fail('requires the measured 31-byte buffer behind the AKB pointer')
    uses=[i for i,key in enumerate(keys) if key=='akbstr' and i!=start]
    offsets=('1','2','3','4','5')
    calls=[i for i in uses if keys[i-2:i+3]==['numstrw','(','akbstr','^',',']]
    writes=[i for i in uses if keys[i+1:i+3]==['^','[']]
    assignments=[i for i in uses if keys[i:i+5]==['akbstr',':=','@','mitbuf',';']]
    if (len(uses)!=8 or tuple(keys[i+3] for i in calls)!=offsets or len(writes)!=2 or len(assignments)!=1
            or keys[writes[0]:writes[0]+5]!=['akbstr','^','[','0',']']
            or keys[writes[1]:writes[1]+7]!=['akbstr','^','[','state','-','3',']']):
        fail('requires exactly the native buffer alias setup, calls and byte stores')
    var=next(i for i in range(start-1,0,-1) if keys[i]=='var')
    return [(tokens[var].start,tokens[var].start,'  TAPCAkbLine = array[0..30] of System.Byte; '),
            (tokens[start+3].start,tokens[start+6].end,'TAPCAkbLine')]

def command_byte_edits(tokens, *, monitor=False):
    keys=[token.text.lower() for token in tokens]
    reads=[('c + 1','st',0),('c + 2','st',1),('5','stn',0),('6','stn',1)]
    reads.extend((str(7+index),'stw',index) for index in range(5))
    edits=[]
    for destination,name,index in reads:
        lhs=f'bufdata [ {destination} ] := '.split()
        statement=lhs+[name,'[',str(index),']',';']
        positions=[i for i in range(len(keys)) if keys[i:i+len(statement)]==statement]
        if len(positions)!=(2 if name=='stn' else 1):
            fail(f'requires the exact display byte stores from {name}[{index}]')
        for start in positions:
            first=tokens[start+len(lhs)]
            last=tokens[start+len(statement)-2]
            edits.extend([(first.start,first.start,'Byte('),(last.end,last.end,')')])
    cycle='csypercycle' if monitor else 'cmaincycle'
    patterns=[
        (f'ccyclechanel : dword = cchaneldelay / {cycle} ;'.split(),
         1,6,f'= cChanelDelay div {cycle}'),
        ('hextobyte ( strcrc )'.split(),0,0,'MikroStrings.MikroHexToByte'),
        ("bufdata [ 8 ] := '0' + n ;".split(),5,5,'48'),
        ('strcrc : array [ 2 ] of char ;'.split(),2,7,'array[0..2] of System.Byte'),
    ]
    if not monitor:
        patterns.append(('if long . 21 then long :='.split(),
                         1,3,'(System.LongWord(long) and $00200000) <> 0'))
    for pattern,first,last,replacement in patterns:
        positions=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(positions)!=1:
            fail(f'requires the exact display byte pattern {" ".join(pattern)}')
        start,=positions
        edits.append((tokens[start+first].start,tokens[start+last].end,replacement))
    return edits



def response_record_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    edits=[]
    for digits,roots in ((8,('tmitdata8','tmitdata12')),(4,('tmitdata4',))):
        for record in roots:
            start=keys.index(record)
            if keys[start+1:start+3]!=['=','record']:
                fail('requires a verified Mitsubishi reply record')
            end=keys.index('end',start)
            fields=[i for i in range(start+3,end) if keys[i] in {f'b{n}' for n in range(digits)}]
            if [keys[i] for i in fields]!=[f'b{n}' for n in reversed(range(digits))]:
                fail('requires the measured Mitsubishi reply digit order')
            pointer=record[1:]
            uses=[i+3 for i in range(len(keys)-3) if keys[i:i+3]==[pointer,'^','.']
                  and keys[i+3] in {f'b{n}' for n in range(digits)}]
            expected=[f'b{n}' for n in reversed(range(digits))] if digits==8 else ['b0','b0']
            if [keys[i] for i in uses]!=expected:
                fail('requires the measured Mitsubishi reply digit references')
            edits.extend((tokens[i].start,tokens[i].end,f'Digit{keys[i][1:]}') for i in fields+uses)
    if {f'digit{n}' for n in range(8)}.intersection(keys):
        fail('requires unshadowed Mitsubishi reply digit names')
    return edits



def uart_status_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    stores=[i for i,key in enumerate(keys) if key=='inpuartphys']
    source_bits=(0,10,2,3,5,7,15,8)
    if len(stores)!=24:
        fail('requires twenty-four verified UART status bit assignments')
    edits=[]
    for destination,start in enumerate(stores):
        bit=source_bits[destination%8]
        if keys[start:start+8]!=['inpuartphys','.',str(destination),':=','dw','.',str(bit),';']:
            fail('requires the exact Mitsubishi UART status bit mapping')
        mask=0xffffffff^(1<<destination)
        write=(f'uPerf.InpUARTPhys := (uPerf.InpUARTPhys and System.LongWord(${mask:08X})) '
               f'or (((dw shr {bit}) and System.LongWord(1)) shl {destination})')
        edits.append((tokens[start].start,tokens[start+6].end,write))
    return edits



def response_condition_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    edits=[]
    for destination,remainder in (
            ('msjogmode',"mitdata4 ^ . b0 = '2' ;".split()),
            ('sjogliftbit',"jogposition . tom = '2' ;".split())):
        pattern=[destination,':=',*remainder]
        positions=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(positions)!=1:
            fail(f'requires the exact {destination} byte test')
        start,=positions
        compare=tokens[start+len(pattern)-2]
        edits.extend([
            (tokens[start].start,tokens[start+1].end,'if'),
            (compare.start,compare.end,f'50 then {destination} := 1 else {destination} := 0'),
        ])
    literals=[]
    for i in range(len(keys)-5):
        if (keys[i] in ('mitdata0','mitdata4','mitdata8') and keys[i+1:i+3]==['^','.']
                and keys[i+3] in ('addr','err') and keys[i+4]=='='):
            item=tokens[i+5]
            allowed={'addr':{"'1'","'2'","'3'"},'err':{"'A'","'a'"}}
            if item.text not in allowed[keys[i+3]]:
                fail('requires a verified single-byte Mitsubishi reply identifier')
            literals.append((item.start,item.end,str(ord(item.text[1]))))
    if len(literals)!=15:
        fail('requires five verified Mitsubishi reply address and status checks')
    return edits+literals



def frame_parameter_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    specs=(('calcrcforbufdata','bufdata','40','c','byte'),
           ('setmotspeed','res','14','dist','word'),
           ('setaccdec','res','18','accdec','dword'),
           ('settravdis','res','18','dist','dword'))
    edits=[]
    for routine,param,capacity,argument,kind in specs:
        header=f'procedure {routine} ( var {param} : string [ {capacity} ] ; {argument} : {kind} ) ;'.split()
        sites=[i for i in range(len(keys)) if keys[i:i+len(header)]==header]
        if len(sites)!=2:
            fail(f'requires both verified {routine} buffer declarations')
        edits.extend((tokens[i+7].start,tokens[i+9].end,'') for i in sites)
        if routine=='calcrcforbufdata':
            implementation=sites[1]+len(header)
            stop=keys.index('end',implementation)
            refs=[i+4 for i in sites]+[i for i in range(implementation,stop) if keys[i]=='bufdata']
            if len(refs)!=5 or 'framebuf' in keys:
                fail('requires a separate CRC buffer with three verified indexed uses')
            edits.extend((tokens[i].start,tokens[i].end,'FrameBuf') for i in refs)
    return edits




def jog_numeric_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    specs={
        'jogposition . setmotorspeed := vspeed * 60.0 / csteplift / cimprevmotlift ;':
            'System.Word(APCGozWindowReal.LegacyF32ToUInt32('
            '(vSpeed*System.Single(60.0)/System.Single(cStepLIFT))/System.Single(cImpRevMotLIFT)))',
        'jogposition . settravdis := absr ( vdistl ) / csteplift ;':
            'APCGozWindowReal.LegacyF32ToUInt32(AbsR(vDistL)/System.Single(cStepLIFT))',
    }
    edits=[]
    if keys[1]=='umaincycle':
        main='procedure maincycle ( ) ; var wres : word ; begin'.split()
        next_routine='procedure jogliftto ( vdistl , vspeed : real ) ; begin'.split()
        starts=[i for i in range(len(keys)) if keys[i:i+len(main)]==main]
        ends=[i for i in range(len(keys)) if keys[i:i+len(next_routine)]==next_routine]
        if len(starts)!=1 or len(ends)!=1 or starts[0]>=ends[0] or keys[ends[0]-2:ends[0]]!=['end',';']:
            fail('requires the verified MainCycle boundaries for the optimizer workaround')
        edits.extend(((tokens[starts[0]].start,tokens[starts[0]].start,'{$push}{$optimization NOCSE} '),
                      (tokens[ends[0]].start,tokens[ends[0]].start,'{$pop} ')))
        specs['wres := mainvar . programline . arreal [ 0 ] + 0.005 ;']=(
            'System.Word(APCGozWindowReal.LegacyF32ToUInt32(MainVar.ProgramLine.ArReal[0]+System.Single(0.005)))')
        data=((21,'mainvar . glzlifttel * 2000.0','MainVar.glZLifttel*System.Single(2000.0)'),
              (22,'mainvar . cumfeedpuls / cimpmetrliftenc * 2000.0',
               '(System.Single(MainVar.CumFeedPuls)/System.Single(cImpMetrLIFTEnc))*System.Single(2000.0)'))
        for channel,expr,code in data:
            pattern=f'pgadddata ( {channel} , {expr} ) ;'.split()
            sites=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
            if len(sites)!=1:
                fail('requires the two binary32 PowerGraph inputs')
            i,=sites
            edits.append((tokens[i+4].start,tokens[i+len(pattern)-3].end,
                          f'System.SmallInt(APCGozWindowReal.LegacyF32ToInt32({code}))'))
        edits.extend(hash_track_word_edits(tokens))
    for clause,replacement in specs.items():
        pattern=clause.split()
        sites=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(sites)!=1:
            fail('requires both measured binary32 JOG command conversions')
        i,=sites
        edits.append((tokens[i+pattern.index(':=')+1].start,tokens[i+len(pattern)-2].end,replacement))
    return edits


def hash_track_word_edits(tokens, report_error=fail):
    keys=[token.text.lower() for token in tokens]
    edits=[]
    for name,offset,index in (('hiword',2,1),('loword',0,0)):
        pattern=f'{name} ( mainvar . hashtrack ) := mainvar . programline . arlongint [ {index} ] ;'.split()
        sites=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(sites)!=2:
            report_error('requires both pairs of halfword stores to HashTrack')
        for i in sites:
            code=(f'System.PWord(System.PtrUInt(@MainVar.HashTrack)+{offset})^ := '
                  f'System.Word(MainVar.ProgramLine.ArLongint[{index}])')
            edits.append((tokens[i].start,tokens[i+len(pattern)-2].end,code))
    return edits
