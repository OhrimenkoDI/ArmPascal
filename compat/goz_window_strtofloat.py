"""Pin the shared decimal conversion in the verified NumStrF sources."""

import hashlib


FIX = 'goz-window-strtofloat'
SHUTTLE_FIX = 'goz-shuttle-strtofloat'
TARGET = 'STM32F767ZI'
SOURCE_SHA = '12e3efdb4fcb2dc3538d3da018d65c486f51962e56acf8bc79d31020ab927169'
SHUTTLE_SOURCE_SHA = '7199923a421148d3e69a37b930047065856cbaed2d8e3e0994f3b4cc75b81f63'
PROFILES = (FIX,SHUTTLE_FIX)
UNIT = 'APCGozWindowReal'
HEADER = 'function numstrf ( var source : string ; n : word ) : real ;'.split()
BODY = ('begin numstrs ( source , str50 , n ) ; ltrim ( str50 ) ; '
        'rtrim ( str50 ) ; result := strtofloat ( str50 ) ; end ;').split()
STATIC_BUFFER = 'var str50 : string [ 500 ] ;'.split()


def fail(message,fix=FIX):
    raise ValueError(f'FIX001: {fix} {message}')


def plan(inputs,texts,*,fix=FIX):
    digest = SOURCE_SHA if fix==FIX else SHUTTLE_SOURCE_SHA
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
    if (keys[interface:interface+len(HEADER)] != HEADER
            or keys[implementation:implementation+len(HEADER)+len(BODY)] != HEADER+BODY):
        fail('requires the proven NumStrF call on str50 and its preprocessing order')
