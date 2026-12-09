"""Verify the one indexed WITH in GOZ-Window's AddCodeLine."""

import hashlib

from .with_scopes import ApprovedWith


FIX = 'goz-window-compile-with'
TARGET = 'STM32F767ZI'
COMPILE_SHA = '97cac3b9abf396eee9df8d51f259dfc2e6470ea883f49a62ec7f7a9a5789c98e'
OWNER_SHA = 'e2401d25bce6c9384d43a0aff0c8e7969a627d73bce1ac206f0d019a2d6c0b67'
HEADER = 'with arprograms [ mainvar . compilestate . progcount ] do begin'.split()
ARRAY = 'arprograms : array [ 0 .. cmaxprogramlength - 1 ] of tprogramlines ;'.split()
BODY = ('commanddw := mhextodwordhl ( str , s , er ) ; if er = - 1 then exit ; '
        'for i := 0 to higher ( commanddw ) - 1 do begin '
        'arlongint [ i ] := mhextodwordhl ( str , s , er ) ; if er = - 1 then exit ; end ; '
        'for i := 0 to hi ( commanddw ) - 1 do begin '
        'arreal [ i ] := mhextorealhl ( str , s , er ) ; if er = - 1 then exit ; end ;').split()
MEMBERS = {'commanddw','arlongint','arreal'}
INDEX_AND_TYPES = {'mainvar','tprogramlines','cmaxprogramlength'}
PARSE_FUNCTIONS = {'mhextowordhl','mhextodwordhl','mhextorealhl'}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs, texts):
    paths = {COMPILE_SHA:[],OWNER_SHA:[]}
    for path,text in zip(inputs,texts):
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest in paths:
            if raw.decode('cp1251') != text:
                fail('source changed while planning verified modules')
            paths[digest].append(str(path))
    if any(len(matches) != 1 for matches in paths.values()):
        fail(f'requires unchanged uCompile ({COMPILE_SHA}) and uMainVar ({OWNER_SHA})')
    return {'id':FIX,'version':1,'stage':'frontend','source':paths[COMPILE_SHA][0],
            'sha256':COMPILE_SHA,'recordSource':paths[OWNER_SHA][0],'recordSha256':OWNER_SHA,
            'behavior':'Preserve the indexed WITH, one selected record, and original field stores'}


def verify_project(modules, applied, target):
    selected = next((row for row in applied if row['id'] == FIX),None)
    if selected is None:
        return {}
    if target != TARGET:
        fail(f'requires {TARGET}')

    from .scoped_aliases import declared_names
    from .sbit_bindings import public_names

    names = {path:[module for module in modules if module.path == selected[path]]
             for path in ('source','recordSource')}
    if any(len(matches) != 1 for matches in names.values()):
        fail('requires both verified active modules')
    unit, = names['source']
    owner, = names['recordSource']
    if not unit.is_unit or unit.name != 'ucompile' or not owner.is_unit or owner.name != 'umainvar':
        fail('requires uCompile and its uMainVar record owner')
    keys = unit.keys
    imports = {name for name,position in unit.imports if unit.public(position)}
    if imports != {'umainvar','ulibproc','umessage'}:
        fail('requires the verified public USES of uCompile')
    for name in sorted(imports):
        visible = [module for module in modules if module.is_unit and module.name == name]
        if len(visible) != 1:
            fail(f'requires one visible {name} unit')
        exported = public_names(visible[0])
        expected = INDEX_AND_TYPES if name == 'umainvar' else PARSE_FUNCTIONS if name == 'ulibproc' else set()
        if exported.intersection(INDEX_AND_TYPES|PARSE_FUNCTIONS) != expected:
            fail(f'but {name} conflicts with the verified index, type, or parser declarations')
    declarations = declared_names(unit)
    arrays = [i for i in declarations if keys[i] == 'arprograms']
    if len(arrays) != 1 or not unit.public(arrays[0]) or keys[arrays[0]:arrays[0]+len(ARRAY)] != ARRAY:
        fail('requires the single verified arPrograms declaration')
    local_names = {keys[i] for i in declarations}
    if local_names.intersection(INDEX_AND_TYPES|PARSE_FUNCTIONS|MEMBERS):
        fail('found a local declaration conflicting with a verified name')

    locations = [i for i,key in enumerate(keys) if key == 'with']
    if len(locations) != 1:
        fail('requires exactly one indexed WITH')
    start, = locations
    body = start+len(HEADER)
    end = body+len(BODY)
    if keys[start:end+2] != HEADER+BODY+['end',';']:
        fail('requires the proven indexed WITH header and AddCodeLine field body')
    fields = frozenset(unit.tokens[i].start for i in range(body,end) if keys[i] in MEMBERS)
    return {unit.path:ApprovedWith(start,end,fields)}
