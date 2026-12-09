"""Verify the indexed WITH shared by the pinned AddCodeLine sources."""

import hashlib

from .aero15t_dtcm import MAINVAR_SHA256 as AERO_OWNER_SHA
from .with_scopes import ApprovedWith


FIX = 'goz-window-compile-with'
SHUTTLE_FIX = 'goz-shuttle-compile-with'
G2T_FIX = 'goz-g2t-compile-with'
AERO_FIX = 'aero15t-compile-with'
TARGET = 'STM32F767ZI'
COMPILE_SHA = '97cac3b9abf396eee9df8d51f259dfc2e6470ea883f49a62ec7f7a9a5789c98e'
OWNER_SHA = 'e2401d25bce6c9384d43a0aff0c8e7969a627d73bce1ac206f0d019a2d6c0b67'
PROFILES = {
    FIX:(COMPILE_SHA,OWNER_SHA),
    AERO_FIX:('1df42f1315ecfe7ed9b766bd3ee47262985c671fff592f55743ad8fcfff5cb03',AERO_OWNER_SHA),
    SHUTTLE_FIX:('e501228bf9c822af53d5970d58c371b4524816e8671910ddd9228258f1ddde45',
                 '7ccdc10b87f7cb2764e50c98941e0fbb1576147608c9ac5bbed924d9d7de9d8a'),
    G2T_FIX:('c17c510abf6b5482740d83371b426611ef3032a282d0480f527d72b1aa10f5fd',
             'b35e93a4a9ddc3e27a51c587a5db5deb0e267c4f6b5d8de79b0cdf19376241cc'),
}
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


def reject(fix,message):
    raise ValueError(f'FIX001: {fix} {message}')


def plan(inputs, texts, *, fix=FIX):
    compile_sha, owner_sha = PROFILES[fix]
    paths = {compile_sha:[],owner_sha:[]}
    for path,text in zip(inputs,texts):
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest in paths:
            if raw.decode('cp1251') != text:
                reject(fix,'source changed while planning verified modules')
            paths[digest].append(str(path))
    if any(len(matches) != 1 for matches in paths.values()):
        reject(fix,f'requires unchanged uCompile ({compile_sha}) and uMainVar ({owner_sha})')
    return {'id':fix,'version':1,'stage':'frontend','source':paths[compile_sha][0],
            'sha256':compile_sha,'recordSource':paths[owner_sha][0],'recordSha256':owner_sha,
            'behavior':'Preserve the indexed WITH, one selected record, and original field stores'}


def verify_project(modules, applied, target):
    rows = [row for row in applied if row['id'] in PROFILES]
    if not rows:
        return {}
    if len(rows)!=1:
        reject(FIX,'requires one AddCodeLine source profile')
    selected,=rows

    def fail(message):
        reject(selected['id'],message)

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
