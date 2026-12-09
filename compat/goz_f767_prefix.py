"""Materialize measured ASCII prefixes for the pinned F767 Pascal projects."""

from .eth_mmio_f767 import pin_sources

FIX='goz-f767-prefix-literals'
PROFILES={
    'goz-shuttle':{
        'utranslate':'2bd2b97ba9ddc19061c6777ec5597a71a9f6807c241e038b37fc9da13bff34ce',
        'ulibproc':'7199923a421148d3e69a37b930047065856cbaed2d8e3e0994f3b4cc75b81f63',
        'unavicam':'c6816784aaf82a09867f2a517a8fe2ce3b412ce4b9c51637699603c273485e42',
    },
    'aero15t':{
        'utranslate':'76654fe443409fbe45d5d0aa143775efe23d8984d4cb8cd3487da0901e250c62',
        'ulibproc':'57b19e5247805c55fead80fa4733ab4c2d6fee622496b0fc8a59f393d30a7704',
        'umastermodel':'7d87df47d7a91714996be4055b585fea9978c1e1b7c984e756af268dd495e41d',
        'uethetconsttypevar':'5029027211fd9861352ca6293b39acaec1113490617a6cd7c1879b81cfc18159',
        'ucrc16':'1a3757677a9c8922f48902a772402be20bb2000e3ecc5d213b5384a6da77c072',
    },
    'goz-g2t':{
        'utranslate':'cac7dd77871bad18451bb0ded13180812ccefa2d223b6b099b178425f0e4e4ac',
        'ulibproc':'e3e3e9be5bcb0d32f8e91682ef42a89ce74c5ce72a8f1955aff6efe588c12d49',
        'unavicam':'a8319287121699d93d760e51b10b1017070f76a7c96de17ba36c569f4464986a',
    },
}


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs,sources):
    import hashlib

    owners=[path for path in inputs if path.stem.casefold()=='ulibproc']
    if len(owners)!=1:
        fail('requires a single pinned string helper unit')
    sha=hashlib.sha256(owners[0].read_bytes()).hexdigest()
    layouts=[profile for profile,modules in PROFILES.items() if modules['ulibproc']==sha]
    if len(layouts)!=1:
        fail('requires a known string helper version')
    layout,=layouts
    pinned=pin_sources(inputs,sources,PROFILES[layout],fail)
    return {'id':FIX,'stage':'frontend','version':1,'source':pinned['ulibproc'],'sha256':sha,
            'modules':pinned,'layout':layout,
            'behavior':'Pass known prefix literals to the verified read-only comparison'}


def apply_project(prepared,inputs,applied,target,layout):
    selected=next((fix for fix in applied if fix['id']==FIX),None)
    if selected is None:
        return prepared
    if target!='STM32F767ZI' or selected['layout']!=layout:
        fail('requires the matching verified STM32F767ZI project layout')
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    result=prepared.copy()
    for module,path in selected['modules'].items():
        index=next(i for i,source in enumerate(inputs) if str(source)==path)
        source,mapping=prepared[index]
        tokens=[token for token in tokenize(source,path) if token.kind not in ('comment','space')]
        if module=='ucrc16':
            continue  # The source supplies the two public CRC routines.
        if module=='ulibproc':
            edits=helper_edits(tokens)
        elif module=='umastermodel':
            edits=aero_packet_edits(tokens)
        elif module=='uethetconsttypevar':
            verify_packet_buffer(tokens)
            continue
        else:
            edits=literal_edits(tokens)
        result[index]=replace_mapped_text(mapping,edits)
    return result


def helper_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    signature='function testfirststr ( b : byte ; var st1 , st2 : string ) : boolean ;'.split()
    body='var i : byte ; begin result := true ; for i := 0 to b - 1 do result := result and ( st1 [ i ] = st2 [ i ] ) ; end ;'.split()
    sites=[i for i in range(len(keys)) if keys[i:i+len(signature)]==signature]
    if len(sites)!=2 or sum(key=='testfirststr' for key in keys)!=2:
        fail('requires the matching public and implementation signatures')
    entry=sites[1]+len(signature)
    if keys[entry:entry+len(body)]!=body:
        fail('requires the read-only prefix comparison body')
    names={'st1':'APCPrefixBytes','st2':'APCSampleBytes'}
    if {name.lower() for name in names.values()}.intersection(keys):
        fail('generated prefix buffer name already exists')
    edits=[(tokens[i+7].start,tokens[i+12].end,'const APCPrefixBytes,APCSampleBytes: array of System.Byte') for i in sites]
    edits.extend((tokens[j].start,tokens[j].end,names[keys[j]]) for j in range(entry,entry+len(body)) if keys[j] in names)
    cursor=tokens[entry+body.index('result')]
    guard='if (System.High(APCPrefixBytes) < System.Integer(b)-1) or (System.High(APCSampleBytes) < System.Integer(b)-1) then Exit(False); '
    edits.append((cursor.start,cursor.start,guard))
    return edits


def one_site(keys, shape, reason):
    sites = [i for i in range(len(keys)) if keys[i:i+len(shape)] == shape]
    if len(sites) != 1:
        fail(reason)
    return sites[0]


def verify_packet_buffer(tokens):
    keys = [token.text.lower() for token in tokens]
    shape = 'pultrubuf : array [ 1400 ] of byte ; pultrucount : word ; pultrudatafull : boolean ;'.split()
    one_site(keys, shape, 'requires the bounded byte buffer, length and ready flag')


def aero_packet_edits(tokens):
    keys = [token.text.lower() for token in tokens]
    header = 'procedure masterrealtimepult ( ) ; var bufstring : ^ string [ 255 ] ; begin'.split()
    start = one_site(keys, header, 'requires the original local packet string alias')
    cleared = 'if not pultrudatafull then exit ; pultrudatafull := false ;'.split()
    flag = start+len(header)
    if keys[flag:flag+len(cleared)] != cleared or keys.count('bufstring') != 3:
        fail('requires a ready flag reset and one non-escaping packet alias')
    address = 'bufstring := @ pultrubuf [ 0 ] ;'.split()
    pointer = one_site(keys, address, 'requires the byte buffer base as the only alias assignment')
    if keys[pointer+len(address):pointer+len(address)+3] != ['if','testfirststr','(']:
        fail('requires direct comparison after alias assignment')
    copy = 'memcpy ( @ mainvar . srl1pack . head [ 1 ] , @ pultrubuf [ 0 ] , sizeof ( tsrl1pack ) ) ;'.split()
    destination = one_site(keys, copy, 'requires the existing whole-record copy starting at Head[1]')
    if not start < flag < pointer < destination:
        fail('requires one straight-line packet consumer')

    first_var = start+5
    first_statement_end = tokens[flag+len(cleared)-1].end
    guard = (' if (PultRUCount < System.SizeOf(TSRL1Pack)) or '
             '(PultRUCount > System.SizeOf(PultRUbuf)) then Exit;')
    edits = literal_edits(tokens, raw_alias=('bufstring','PultRUbuf'))
    if 'uses' not in keys:
        fail('requires a direct USES clause for the CRC source dependency')
    uses = keys.index('uses')
    uses_end = keys.index(';',uses+1)
    if 'ucrc16' not in keys[uses+1:uses_end]:
        offset = tokens[uses_end].start
        edits.append((offset,offset,', uCRC16'))
    return edits + [
        (tokens[first_var].start,tokens[flag-2].end,''),
        (first_statement_end,first_statement_end,guard),
        (tokens[pointer].start,tokens[pointer+len(address)-1].end,''),
        (tokens[destination+3].start,tokens[destination+10].end,'MainVar.SRL1Pack'),
    ]


def literal_edits(tokens, *, raw_alias=None):
    keys=[token.text.lower() for token in tokens]
    sites=[i for i,key in enumerate(keys) if key=='testfirststr']
    if not sites or ('const' not in keys and raw_alias is None):
        fail('requires calls in a unit with a constant section')
    declarations={}
    edits=[]
    for i in sites:
        if (keys[i+1:i+2]!=['('] or not keys[i+2].isascii() or not keys[i+2].isdecimal()
                or keys[i+3]!=',' or tokens[i+4].kind!='literal' or keys[i+5]!=','
                or tokens[i+6].kind!='id'):
            fail('requires literal-count calls with one ASCII prefix and one named buffer')
        if raw_alias is None:
            if keys[i+7:i+8] != [')']:
                fail('requires one named buffer')
        elif len(sites) != 1 or keys[i+6:i+9] != [raw_alias[0],'^',')']:
            fail('requires one direct dereference of the verified packet alias')
        else:
            edits.append((tokens[i+6].start,tokens[i+7].end,raw_alias[1]))
        literal=tokens[i+4]
        from .literals import constant_string
        prefix=constant_string([literal]).encode('ascii')
        if not 1<=int(keys[i+2])<=len(prefix)+1:
            fail('the comparison count exceeds the literal buffer')
        name=declarations.setdefault(prefix,f'APCTestPrefix{len(declarations)}')
        if name.lower() in keys:
            fail('generated prefix name already exists')
        edits.append((literal.start,literal.end,name))
    insertion=tokens[keys.index('implementation' if raw_alias else 'const')].end
    declarations=' '.join(f'{name}: array[0..{len(value)}] of System.Byte = ({",".join(map(str,value))},0);'
                          for value,name in declarations.items())
    edits.append((insertion,insertion,(' const ' if raw_alias else ' ')+declarations+' '))
    return edits
