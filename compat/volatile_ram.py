"""Preserve accesses to directly declared private volatile DWord storage."""

from .callback_project import Module
from .ram_scopes import ScalarScopes
from .sbit_bindings import named_with_scopes, public_names


def lower_volatile_ram(tokens, path, project=None, approved_with=None):
    from .frontend import CompatibilityError

    keys=[token.text.casefold() for token in tokens]
    declarations=[i for i in range(5,len(keys)-1)
                  if keys[i:i+2]==['volatile',';'] and keys[i-5] in ('var',';')
                  and tokens[i-4].kind=='id' and keys[i-3]==':'
                  and keys[i-2] in ('dword','longword') and keys[i-1]==';'
                  and keys[i+2:i+3]!=['sfr']]
    if not declarations:
        return [], set()

    def fail(i,message):
        raise CompatibilityError(path,tokens[i],'MP005',message)

    def unsupported(_i,_message):
        raise ValueError

    module=Module(tokens,path)
    try:
        scopes=ScalarScopes(module,{'dword':'dword','longword':'longword'},unsupported)
    except ValueError:
        fail(declarations[0],'Volatile RAM requires verifiable procedure and variable scopes')
    imports={owner.name:owner for owner in getattr(project,'modules',()) if owner.is_unit}
    visible=set()
    for name,_ in module.imports:
        if name in imports:
            visible.update(public_names(imports[name]))
    if (scopes.names.keys() | visible) & {'dword','longword'}:
        fail(declarations[0],'Volatile RAM requires an unshadowed 32-bit storage type')
    with_ranges=named_with_scopes(module,approved_with)

    edits, allowed, slots={},set(),{}
    for i in declarations:
        name=keys[i-4]
        bindings=scopes.names.get(name,())
        if (len(bindings)!=1 or bindings[0].declaration!=i-4 or bindings[0].scope!=0
                or bindings[0].storage!='module' or module.public(i)):
            fail(i,'Volatile RAM requires one private module-level DWord declaration')
        slots[name]=i-4
        edits[tokens[i].start,tokens[i+1].end]=''
        allowed.add(tokens[i].start)

    def end_of_value(start):
        depth=0
        for i in range(start,len(tokens)):
            key=keys[i]
            if key in ('(','['):
                depth+=1
            elif key in (')',']'):
                depth-=1
            elif not depth and key in (';','else','end','until','except','finally'):
                return i
            if depth<0:
                break
        fail(start,'Volatile write requires a complete assignment expression')

    for i,name in enumerate(keys):
        if name not in slots or i==slots[name] or tokens[i].kind!='id':
            continue
        if i<slots[name] or with_ranges is None or any(start<=i<=end for start,end in with_ranges):
            fail(i,'Volatile RAM reference is outside its verified lexical scope')
        before,after=keys[i-1:i],keys[i+1:i+2]
        if before in (['@'],['.'],['for']) or after in (['.'],['['],['^']):
            fail(i,'Volatile RAM does not support qualified, indexed or address-taking access')
        token=tokens[i]
        if after==[':=']:
            if before not in ([';'],['begin'],['then'],['else'],['do'],['repeat']):
                fail(i,'Volatile write requires a direct assignment')
            end=end_of_value(i+2)
            if end==i+2:
                fail(i,'Volatile write requires a value')
            edits[token.start,token.start]='MikroCompat.__APCVolatileStore32(@'
            edits[tokens[i+1].start,tokens[i+1].end]=','
            edits[tokens[end-1].end,tokens[end-1].end]=')'
        else:
            if i>=2 and before==['('] and keys[i-2] in ('inc','dec','read','readln','sizeof'):
                fail(i,'Volatile RAM requires an explicit read or write')
            edits[token.start,token.end]=f'MikroCompat.__APCVolatileLoad32(@{token.text})'
    return [(first,last,edit) for (first,last),edit in edits.items()],allowed
