"""Pin the shared decimal conversion in the verified NumStrF sources."""

import hashlib


FIX = 'goz-window-strtofloat'
SHUTTLE_FIX = 'goz-shuttle-strtofloat'
G2T_FIX = 'goz-g2t-strtofloat'
AERO_FIX = 'aero15t-strtofloat'
TARGET = 'STM32F767ZI'
SOURCE_SHA = '12e3efdb4fcb2dc3538d3da018d65c486f51962e56acf8bc79d31020ab927169'
SHUTTLE_SOURCE_SHA = '7199923a421148d3e69a37b930047065856cbaed2d8e3e0994f3b4cc75b81f63'
G2T_SOURCE_SHA = 'e3e3e9be5bcb0d32f8e91682ef42a89ce74c5ce72a8f1955aff6efe588c12d49'
AERO_SOURCE_SHA = '57b19e5247805c55fead80fa4733ab4c2d6fee622496b0fc8a59f393d30a7704'
PROFILES = {FIX:SOURCE_SHA, SHUTTLE_FIX:SHUTTLE_SOURCE_SHA, G2T_FIX:G2T_SOURCE_SHA, AERO_FIX:AERO_SOURCE_SHA}
UNIT = 'APCGozWindowReal'
HEADER = 'function numstrf ( var source : string ; n : word ) : real ;'.split()
BODY_PREFIX = 'begin numstrs ( source , str50 , n ) ; ltrim ( str50 ) ; rtrim ( str50 ) ;'
BODY_RESULT = 'result := strtofloat ( str50 ) ; end ;'
BODY = (BODY_PREFIX+' '+BODY_RESULT).split()
G2T_CONCAT = "str50 := str50 + '.0' ;"
G2T_BODY = (BODY_PREFIX+" if strstr ( str50 , '.' ) = dword ( - 1 ) then begin "+
            G2T_CONCAT+' end ; '+BODY_RESULT).split()
EXTRACTOR = (
    'procedure numstrs ( var source , receiver : string ; n : word ) ; '
    'var s , e : word ; c , i : integer ; begin '
    'c := - 1 ; s := 0 ; i := - 1 ; e := length ( source ) ; '
    'while ( s < e ) do begin '
    "if ( source [ s ] = '=' ) and ( i = - 1 ) then begin i := 0 ; end else "
    "if ( source [ s ] = ';' ) and ( i <> - 1 ) then begin "
    'inc ( i ) ; if ( i > n ) then begin s := e ; end ; end else '
    "if ( source [ s ] = '*' ) and ( i <> - 1 ) then begin s := e ; end else "
    'if i = n then begin inc ( c ) ; receiver [ c ] := source [ s ] ; end ; '
    'inc ( s ) ; end ; inc ( c ) ; receiver [ c ] := # 0 ; end ;'
).split()
G2T_SUFFIX_CODE = (
    'begin __APCStringDecimalEnd := MikroStrings.MikroStringLength(str50); '
    'if __APCStringDecimalEnd > System.High(str50)-2 then Exit(0.0); '
    'str50[__APCStringDecimalEnd] := 46; '
    'str50[__APCStringDecimalEnd+1] := 48; '
    'str50[__APCStringDecimalEnd+2] := 0; end'
)
STATIC_BUFFER = 'var str50 : string [ 500 ] ;'.split()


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
            'behavior':'Preserve legacy binary32 decimal order and return positive zero for invalid input'}


def source_for_target(applied,target,fpu):
    rows = [row for row in applied if row['id'] in PROFILES]
    if not rows:
        return None
    if len(rows)!=1:
        fail('requires a single NumStrF source profile')
    row,=rows
    if target != TARGET:
        fail(f'requires {TARGET}',row['id'])
    if fpu != 'VFPV3_D16':
        fail('requires the hardware FPU to preserve the measured binary32 evaluation order',row['id'])
    return row['source']


def verify_call(tokens):
    keys = [token.text.lower() for token in tokens]
    if keys[:3] != ['unit','ulibproc',';'] or 'implementation' not in keys:
        fail('requires a verified uLibProc unit')
    boundary = keys.index('implementation')
    buffer = boundary+1
    if keys[buffer:buffer+len(STATIC_BUFFER)] != STATIC_BUFFER:
        fail('requires the verified str50:string[500] buffer')
    declarations = [i-1 for i,key in enumerate(keys) if key == 'numstrf' and keys[i-1] == 'function']
    if len(declarations) != 2 or not declarations[0] < boundary < declarations[1] or keys.count('strtofloat') != 1:
        fail('requires one NumStrF declaration and one implementation with one StrToFloat call')
    interface,implementation = declarations
    first = implementation+len(HEADER)
    if keys[interface:interface+len(HEADER)]!=HEADER or keys[implementation:first]!=HEADER:
        fail('requires the proven NumStrF call on str50 and its preprocessing order')
    if keys[first:first+len(BODY)]==BODY:
        return [], None
    if keys[first:first+len(G2T_BODY)]!=G2T_BODY:
        fail('requires the proven NumStrF call on str50 and its preprocessing order')
    extractors = [i-1 for i,key in enumerate(keys) if key=='numstrs' and keys[i-1]=='procedure' and i>boundary]
    if len(extractors)!=1 or keys[extractors[0]:extractors[0]+len(EXTRACTOR)]!=EXTRACTOR:
        fail('requires the proven NumStrS field extractor with decimal suffix')
    extractor, = extractors
    entry = extractor+EXTRACTOR.index('begin')+1
    copy = extractor+EXTRACTOR.index('receiver',EXTRACTOR.index('begin'))
    concat = first+len(BODY_PREFIX.split())+len("if strstr ( str50 , '.' ) = dword ( - 1 ) then begin".split())
    edits = [(tokens[first].start,tokens[first].start,'var __APCStringDecimalEnd:System.LongWord; '),
             (tokens[entry].start,tokens[entry].start,'if System.High(receiver)<0 then Exit; '),
             (tokens[copy].start,tokens[copy].start,
              'if c>=System.High(receiver) then begin receiver[0]:=0; Exit; end; ')]
    return edits, tokens[concat].start
