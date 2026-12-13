"""Bounded readonly Char pointers with a distinct four-byte FPC representation.

No ordinary pointer alias: the backend type rejects implicit qualifier loss and
VAR access to read results. Initial scope: direct module variables and arrays,
direct USES exports, explicit casts, reads, Inc/Dec and DWord address queries.
"""
from dataclasses import dataclass
from .callback_project import Module
from .capacities import CapacityConstants
from .strings import declaration_names

RUNTIME='APCConstPointers'
TYPE=RUNTIME+'.TAPCConstCharPointer'

def enum_declarations(module):
    keys=module.keys;section=None;result=set()
    for i,k in enumerate(keys):
        if k in ('var','type','const','begin','implementation') and not (k=='const' and i and keys[i-1]=='^'):section=k
        if section=='type' and keys[i:i+2]==['=','(']:
            stop=next((j for j in range(i+2,len(keys)) if keys[j] in (')',';')),len(keys))
            result.update(j for j in range(i+2,stop) if module.tokens[j].kind=='id')
    return result

@dataclass(frozen=True)
class Binding:
    name:str
    declaration:int
    pointer:int
    array:bool
    lower:int=0
    upper:int=0
    bound_start:int=-1
    bound_end:int=-1

def definitions(module,strict=False):
    from .frontend import CompatibilityError
    keys=module.keys;tokens=module.tokens;result=[];constants=CapacityConstants(tokens)
    def fail(i,message):raise CompatibilityError(module.path,tokens[i],'MP026',message)
    if strict:
        from .records import parameter_regions
        from .callback_project import headers
        parameters=parameter_regions(tokens)
        # A CONST formal inside a callback signature is not a typed constant.
        # Callback validation diagnoses its unsupported passing convention.
        parameters.extend((start+2, close, False) for start, close, _ in headers(tokens))
        for i,k in enumerate(keys[:-1]):
            if k!='^' or keys[i+1]=='const' or not i or keys[i-1] not in (':','of'):continue
            if any(a<=i<b for a,b,_ in parameters):continue
            section=next((keys[j] for j in range(i-1,-1,-1)
                if keys[j] in ('var','type','const','record','end','procedure','function','operator','begin')
                and not (keys[j]=='const' and j and keys[j-1]=='^')),None)
            if section=='const':fail(i,'Legacy CONST pointers have mutable addresses and are not ordinary FPC typed constants; use a verified VAR ^const form')
    for i in range(len(keys)-2):
        if keys[i:i+2]!=['^','const']:continue
        if keys[i+2]!='char':
            if strict:fail(i,'Only readonly Char pointers have a verified representation')
            continue
        if keys[i+3:i+4]==['(']:continue # explicit cast, checked by the lowering
        array=False;lower=upper=0;first=last=-1;colon=i-1
        if i and keys[i-1]=='of':
            array=True;last=i-2
            first=next((j for j in range(last-1,-1,-1) if keys[j] in ('[',';',':')),None)
            if first is None or keys[first]!='[' or keys[first-1]!='array':
                if strict:fail(i,'Readonly pointer arrays require a direct fixed-size declaration')
                continue
            colon=first-2
            try:
                if '..' in keys[first+1:last]:
                    dots=keys.index('..',first+1,last)
                    lower=constants.expression(first+1,dots);upper=constants.expression(dots+1,last)
                else:
                    count,_=constants.string_capacity(first-1);upper=count-1
                if not 0<=lower<=upper or upper-lower+1>65534:raise ValueError('Unverified readonly pointer array bounds')
            except ValueError as exc:
                if strict:fail(i,str(exc))
                continue
        names=declaration_names(tokens,colon) if colon>=0 and keys[colon]==':' else []
        section_start=module.boundary if module.is_unit and i>module.boundary else 0
        section=next((keys[j] for j in range(colon-1,section_start-1,-1)
            if keys[j] in ('var','type','const','record','end','procedure','function','operator','begin')
            and not (keys[j]=='const' and j and keys[j-1]=='^')),None)
        routine=any(k in ('procedure','function','operator') for k in keys[section_start:i])
        valid=names and section=='var' and not routine and keys[i+3:i+4]==[';']
        if not valid:
            if strict:fail(i,'Readonly pointers require direct module VAR declarations; aliases, fields, parameters and legacy CONST pointers are not yet verified')
            continue
        for n in names:result.append(Binding(keys[n],n,i,array,lower,upper,first,last))
    return result

def lower_const_pointers(tokens,path,project=None):
    from .frontend import CompatibilityError
    local=Module(tokens,path);keys=local.keys
    bindings=definitions(local,True)
    qualifiers=[i for i in range(len(keys)-1) if keys[i:i+2]==['^','const']]
    visible={};available={};owners={};import_declarations={}
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP026',message)
    for dependency,position in local.imports:
        matches=[m for m in getattr(project,'modules',[]) if m.is_unit and m.name==dependency]
        exports=[(m,b) for m in matches for b in definitions(m) if m.public(b.declaration)]
        for m in matches:
            for n in set(m.declarations)|enum_declarations(m):
                if m.public(n):import_declarations.setdefault(m.keys[n],set()).add((m.name,n))
        for m,b in exports:
            if b.name not in keys:continue
            if len(matches)!=1:fail(position,'Readonly pointer import has duplicate source units')
            value=(m.name,b.declaration)
            if b.name in owners and owners[b.name]!=value:fail(position,'Readonly pointer import is ambiguous')
            visible[b.name]=b;owners[b.name]=value
            start=local.boundary if local.is_unit and not local.public(position) else 0
            available[b.name]=min(available.get(b.name,start),start)
    for b in bindings:
        if b.name in visible:fail(b.declaration,'Readonly pointer declaration shadows another visible binding')
        visible[b.name]=b;available[b.name]=b.declaration
    if not qualifiers and not visible:return [],False
    for dependency,position in local.imports:
        if not any(m.is_unit and m.name==dependency for m in getattr(project,'modules',[])):
            fail(position,'Readonly pointer lowering requires known direct USES units')
    if any(k in ('with','class','object') for k in keys):fail(next(i for i,k in enumerate(keys) if k in ('with','class','object')),'Readonly pointers in WITH/class/object scopes are not yet verified')
    declarations=set(local.declarations)|enum_declarations(local)
    for i,k in enumerate(keys):
        if k==':':declarations.update(declaration_names(tokens,i))
    for n in declarations:
        if keys[n]=='char':fail(n,'Readonly Char base type is shadowed')
        if keys[n] in visible and not any(b.name==keys[n] and b.declaration==n for b in bindings):
            fail(n,'Readonly pointer name is shadowed by another declaration')
    for name in visible:
        if name in owners and len(import_declarations.get(name,()))!=1:
            fail(keys.index(name),'Readonly pointer has conflicting imported declarations')
    if 'char' in import_declarations:fail(qualifiers[0] if qualifiers else keys.index(next(iter(visible))),'Imported declaration shadows readonly Char base type')
    edits=[];declaration_tokens=set();handled_bounds=set()
    for b in bindings:
        declaration_tokens.add(b.declaration)
        if b.array and (b.bound_start,b.bound_end) not in handled_bounds:
            handled_bounds.add((b.bound_start,b.bound_end))
            edits.append((tokens[b.bound_start+1].start,tokens[b.bound_start+1].end,f'{b.lower}..{b.upper}'))
            edits.extend((t.start,t.end,'') for t in tokens[b.bound_start+2:b.bound_end])
    for i in qualifiers:
        if keys[i+2:i+3]!=['char']:fail(i,'Only readonly Char pointers have a verified representation')
        cast=keys[i+3:i+4]==['(']
        if not cast and not any(b.pointer==i for b in bindings):fail(i,'Unverified readonly pointer declaration')
        edits.append((tokens[i].start,tokens[i].end,RUNTIME+'.APCMakeConstCharPointer' if cast else TYPE))
        edits.extend((t.start,t.end,'') for t in tokens[i+1:i+3])
    for i,key in enumerate(keys):
        if key not in visible or i in declaration_tokens:continue
        if i<available[key]:fail(i,'Readonly pointer binding is not visible at this location')
        if i and keys[i-1]=='.':fail(i,'Qualified readonly pointer references are not yet verified')
        b=visible[key];end=i
        if keys[i+1:i+2]==['[']:
            if not b.array:fail(i,'Readonly scalar pointer cannot be indexed')
            depth=1;end=i+2
            while end<len(keys) and depth:
                if keys[end]=='[':depth+=1
                elif keys[end]==']':depth-=1
                elif keys[end]==';':break
                if depth:end+=1
            if depth:fail(i,'Unbalanced readonly pointer table index')
        elif b.array:
            if keys[i+1:i+2]==['^']:fail(i,'Readonly pointer table requires an element index')
            continue # SizeOf/table address/storage handled by the compiler.
        if keys[end+1:end+2]==['.']:fail(i,'Readonly pointer implementation members are not source-language fields')
        if keys[end+1:end+2]==['^']:
            prefix=i-1
            while prefix>=0 and keys[prefix]=='(':prefix-=1
            if prefix>=0 and keys[prefix]=='@':fail(i,'Address of a readonly pointee would lose its qualifier')
            edits.append((tokens[end+1].start,tokens[end+1].end,'.ReadValue()'))
        elif i>=2 and keys[i-1]=='(' and keys[end+1:end+2]==[')']:
            caller=i-2
            while caller>=0 and keys[caller]=='(':caller-=1
            call=keys[caller] if caller>=0 else ''
            functions={'inc':'APCIncConstCharPointer','dec':'APCDecConstCharPointer','dword':'APCConstCharAddress'}
            if call in functions:
                if caller and keys[caller-1] in ('.','procedure','function'):fail(caller,'Shadowed or qualified pointer builtin is not verified')
                if any(keys[n]==call for n in declarations):fail(caller,'Readonly pointer builtin is shadowed')
                edits.append((tokens[caller].start,tokens[caller].end,RUNTIME+'.'+functions[call]))
            elif caller>=0 and tokens[caller].kind=='id' and call!='sizeof':
                fail(caller,'Readonly pointer values cannot escape through unverified calls or casts')
    return edits,True
