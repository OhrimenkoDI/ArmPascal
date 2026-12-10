"""Lower legacy caret casts assigned to matching typed pointers."""

from .callback_project import Module
from .ram_scopes import ScalarScopes
from .sbit_bindings import public_names
from .sbit_calls import argument_spans


def lower_typed_pointer_assignments(tokens, path, project=None):
    from .frontend import CompatibilityError

    keys=[token.text.casefold() for token in tokens]
    pointer_types = {'byte': 'System.PByte', 'dword': 'System.PLongWord'}
    casts = [i for i in range(1, len(keys)-2)
             if keys[i] == '^' and keys[i+2] == '('
             and (keys[i+1] == 'dword' or (keys[i+1] == 'byte' and keys[i-1] == ':='))]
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
        fail(casts[0],'Pointer casts require verifiable lexical scopes')
    dependencies = {name for name, _ in module.imports}
    owners = [owner for owner in getattr(project, 'modules', ()) if owner.is_unit and owner.name in dependencies]
    unique_imports = len(owners) == len(dependencies) and {owner.name for owner in owners} == dependencies
    imported = set().union(*(public_names(owner) for owner in owners))
    protected = set(scopes.names) | imported | {module.name}

    edits=[]
    for i in casts:
        pointee = keys[i+1]
        if {pointee, 'system'} & protected:
            fail(i, 'Pointer casts require the unshadowed scalar type and System namespace')
        if i<2 or keys[i-1]!=':=' or tokens[i-2].kind!='id':
            fail(i,'Pointer cast requires direct assignment to a matching pointer')
        if i<3 or keys[i-3] not in ('begin',';','then','else','do','repeat'):
            fail(i,'Pointer cast requires a direct assignment statement')
        scope=scopes.owners[i]
        bindings=[entry for entry in scopes.names.get(keys[i-2],())
                  if entry.scope==scope and entry.declaration<i-2]
        if len(bindings)!=1 or bindings[0].storage!='local':
            fail(i,'Pointer cast requires one directly declared local pointer')
        declaration=bindings[0].declaration
        if keys[declaration+1:declaration+5]!=[':','^',pointee,';']:
            fail(i,'Pointer cast requires the same type as its local pointer')
        args=argument_spans(keys,i+2)
        if len(args)!=1 or keys[args[0][1]+1:args[0][1]+2] not in ([';'],['end'],['else']):
            fail(i,'Pointer cast requires one complete address expression')
        if pointee == 'byte':
            if not unique_imports:
                fail(i,'Byte pointer casts require a unique source for each direct USES unit')
            if keys[args[0][0]] != '@':
                fail(i,'Byte pointer cast requires an explicit address')
        edits.extend(((tokens[i].start,tokens[i].end,''),
                      (tokens[i+1].start,tokens[i+1].end,pointer_types[pointee])))
    return edits
