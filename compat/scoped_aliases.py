"""Explicit Single=Real aliases; no implicit enablement of FPC's Single.

Bounded module declarations and direct USES only. Ambiguous/shadowing scopes
remain rejected rather than relying on FPC's different built-in namespace.
"""
from .callback_project import Module


def declared_names(module):
    from .strings import declaration_names
    result=set(module.declarations)
    for i,key in enumerate(module.keys):
        if key==':':result.update(declaration_names(module.tokens,i))
    return result


def aliases(module):
    keys=module.keys;section=None;module_scope=True;depth=0;result=[]
    for i,key in enumerate(keys):
        if key=='implementation':module_scope=True;section=None
        if key in ('procedure','function','operator','begin'):module_scope=False
        if key=='record':depth+=1
        elif key=='end' and depth:depth-=1
        if not module_scope or depth:continue
        if key in ('type','const','var'):section=key
        if (section=='type' and key=='single' and keys[i-1] in ('type',';')
                and keys[i+1:i+4]==['=','real',';']):result.append(i)
    return result


def allowed_single(tokens,path,project=None):
    from .frontend import CompatibilityError
    module=Module(tokens,path);keys=module.keys
    positions=[i for i,t in enumerate(tokens) if t.kind=='id' and keys[i]=='single']
    if not positions:return set()
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP007',message)
    local=aliases(module);names=declared_names(module)
    declarations=[i for i in names if keys[i]=='single']
    if set(declarations)!=set(local):
        fail(positions[0],'Single requires one module-level Single = Real alias; shadowing is not supported')
    if len(local)>1:fail(local[1],'Duplicate Single aliases are not supported')
    if any(key in ('with','class','object','label') for key in keys):
        fail(positions[0],'Single aliases in WITH/object/class/label scopes are not supported')
    # Enum identifiers do not use colons and are not ordinary type declarations.
    for i in range(len(keys)-1):
        if keys[i:i+2]==['=','(']:
            end=next((j for j in range(i+2,len(keys)) if keys[j]==')'),len(keys))
            if {'single','real'} & set(keys[i+2:end]):
                fail(positions[0],'Single/Real names inside enumerations or aggregate constants require additional scope analysis')
    visible=[];imported_real=False
    for dependency,position in module.imports:
        owners=[m for m in getattr(project,'modules',[]) if m.is_unit and m.name==dependency]
        if len(owners)!=1:fail(position,'Single alias resolution requires a unique source for each direct USES unit')
        owner=owners[0];exported=[i for i in declared_names(owner) if owner.public(i)]
        imported_real |= any(owner.keys[i]=='real' for i in exported)
        for i in exported:
            if owner.keys[i]=='single':
                if i not in aliases(owner):fail(positions[0],'Imported Single is not an explicit Single = Real alias')
                available=module.boundary if module.is_unit and not module.public(position) else 0
                binding=(owner.name,i,available)
                if binding not in visible:visible.append(binding)
    if local:
        if visible:fail(local[0],'Local and imported Single aliases conflict')
        if imported_real or any(keys[i]=='real' for i in names):
            fail(local[0],'Single = Real requires the unshadowed legacy Real type')
        available=local[0]
    else:
        owners={(name,index) for name,index,_ in visible}
        if len(owners)!=1:fail(positions[0],'Single requires an explicit local or directly imported Single = Real alias')
        available=min(start for _,_,start in visible)
    for i in positions:
        if i<available:fail(i,'Single alias is not visible before its declaration/import')
        if i and keys[i-1]=='.':fail(i,'Qualified Single aliases are not supported')
        if i==1:fail(i,'Single cannot be used as a module name')
    return {tokens[i].start for i in positions}
