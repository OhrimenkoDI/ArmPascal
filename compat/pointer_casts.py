"""Lower a legacy caret cast assigned to a typed DWord pointer."""

from .callback_project import Module
from .ram_scopes import ScalarScopes
from .sbit_bindings import public_names
from .sbit_calls import argument_spans


def lower_word_pointer_casts(tokens, path, project=None):
    from .frontend import CompatibilityError

    keys=[token.text.casefold() for token in tokens]
    casts=[i for i in range(len(keys)-2) if keys[i:i+3]==['^','dword','(']]
    if not casts:
        return []

    def fail(i,message):
        raise CompatibilityError(path,tokens[i],'MP007',message)

    def unsupported(_i,_message):
        raise ValueError

    module=Module(tokens,path)
    try:
        scopes=ScalarScopes(module,{},unsupported)
    except ValueError:
        fail(casts[0],'DWord pointer casts require verifiable lexical scopes')
    dependencies={name for name,_ in module.imports}
    if 'dword' in scopes.names or any(
        owner.is_unit and owner.name in dependencies and 'dword' in public_names(owner)
        for owner in getattr(project,'modules',())
    ):
        fail(casts[0],'Pointer casts require the unshadowed DWord type')

    edits=[]
    for i in casts:
        if i<2 or keys[i-1]!=':=' or tokens[i-2].kind!='id':
            fail(i,'DWord pointer cast requires direct assignment to a DWord pointer')
        if i<3 or keys[i-3] not in ('begin',';','then','else','do','repeat'):
            fail(i,'DWord pointer cast requires a direct assignment statement')
        scope=scopes.owners[i]
        bindings=[entry for entry in scopes.names.get(keys[i-2],())
                  if entry.scope==scope and entry.declaration<i-2]
        if len(bindings)!=1 or bindings[0].storage!='local':
            fail(i,'DWord pointer cast requires one directly declared local pointer')
        declaration=bindings[0].declaration
        if keys[declaration+1:declaration+5]!=[':','^','dword',';']:
            fail(i,'DWord pointer cast requires a directly declared DWord pointer')
        args=argument_spans(keys,i+2)
        if len(args)!=1 or keys[args[0][1]+1:args[0][1]+2] not in ([';'],['end'],['else']):
            fail(i,'DWord pointer cast requires one complete address expression')
        edits.extend(((tokens[i].start,tokens[i].end,''),
                      (tokens[i+1].start,tokens[i+1].end,'System.PLongWord')))
    return edits
