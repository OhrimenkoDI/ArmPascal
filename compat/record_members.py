"""Recognize ordinary .bN members without enabling scalar/register bit syntax.

No expression is rewritten. Only direct record variables and VAR parameters
with one unambiguous named record type are exempted from the MP003 bit guard.
"""
import re
from .callback_project import Module
from .records import record_definitions,parameter_regions
from .scoped_aliases import declared_names


def definitions(module):
    result=record_definitions(module.tokens,{})
    for item in result:
        item['nameIndex']=item['start']-(3 if item['packed'] else 2)
        boundary=max([0]+[i for i in range(item['start']) if module.keys[i]=='implementation'])
        item['moduleScope']=not any(k in ('procedure','function','operator','begin')
            for k in module.keys[boundary:item['nameIndex']])
    return result


def allowed_members(tokens,path,project=None,*,include_length=False):
    candidates=[i for i,t in enumerate(tokens) if i>=2 and t.kind=='id'
                and (re.fullmatch(r'b\d+',t.text.lower()) or (include_length and t.text.lower()=='length')) and tokens[i-1].text=='.']
    if not candidates:return set()
    module=Module(tokens,path);keys=module.keys
    if any(k in ('with','class','object') for k in keys):return set()
    records=definitions(module)
    ignored={i for d in records for i in range(d['start'],d['end']+1)}
    names={i for i in declared_names(module) if i not in ignored}
    imported=[];imports_known=True
    for dependency,position in module.imports:
        owners=[m for m in getattr(project,'modules',[]) if m.is_unit and m.name==dependency]
        if len(owners)!=1:imports_known=False;continue
        owner=owners[0]
        available=module.boundary if module.is_unit and not module.public(position) else 0
        imported.append((owner,available))

    def resolve(kind):
        local=[d for d in records if d['name']==kind]
        local_names={i for i in names if keys[i]==kind}
        if local:
            if len(local)!=1:return None
            d=local[0]
            if not d['moduleScope'] or local_names!={d['nameIndex']} or d['fields'] is None:return None
            return d['fields'],d['end']
        if local_names or not imports_known:return None
        bindings={};available=[]
        for owner,start in imported:
            named=[i for i in declared_names(owner) if owner.public(i) and owner.keys[i]==kind]
            if not named:continue
            exported=[d for d in definitions(owner) if d['name']==kind and owner.public(d['nameIndex'])]
            if len(named)!=1 or len(exported)!=1:return None
            d=exported[0]
            if named[0]!=d['nameIndex'] or not d['moduleScope'] or d['fields'] is None:return None
            bindings[(owner.name,d['nameIndex'])]=d['fields'];available.append(start)
        if len(bindings)!=1:return None
        return next(iter(bindings.values())),min(available)

    from .strings import declaration_names
    regions=parameter_regions(tokens);bindings={}
    for i,key in enumerate(keys[:-2]):
        if key!=':' or i in ignored:continue
        declared=declaration_names(tokens,i)
        if not declared:continue
        region=next((r for r in regions if r[0]<=i<r[1]),None)
        section=next((keys[k] for k in range(declared[0]-1,-1,-1)
            if keys[k] in ('var','const','type','begin','end','implementation','procedure','function','operator')),None)
        direct=(tokens[i+1].kind=='id' and keys[i+2] in (';',')')
                and ((region is not None and region[2]) or (region is None and section=='var')))
        for n in declared:
            bindings.setdefault(keys[n],[]).append((n,keys[i+1] if direct else None))
    result=set()
    for i in candidates:
        root=i-2;name=keys[root]
        if tokens[root].kind!='id' or (root and keys[root-1] in ('.','^')):continue
        declared=bindings.get(name,[])
        if not declared or any(kind is None for _,kind in declared):continue
        if {n for n,_ in declared}!={n for n in names if keys[n]==name}:continue
        kinds={kind for _,kind in declared}
        if len(kinds)!=1 or root<min(n for n,_ in declared):continue
        resolved=resolve(next(iter(kinds)))
        if not resolved:continue
        fields,available=resolved
        if root<available or keys[i] not in fields:continue
        # Enum identifiers lack ':'; conservatively reject possible shadowing.
        ambiguous=False
        for j in range(len(keys)-1):
            if keys[j:j+2]==['=','(']:
                end=next((k for k in range(j+2,len(keys)) if keys[k]==')'),len(keys))
                if name in keys[j+2:end]:ambiguous=True;break
        if not ambiguous:result.add(tokens[i].start)
    return result


def length_field_tokens(tokens,path,project=None):
    """Exempt verified record fields from the legacy string LENGTH intrinsic.

    Declarations are taken from complete named record layouts. Accesses keep
    the same scope/type restrictions as ordinary bN members; no dotted-name
    exemption for unknown objects, unit-qualified calls or pointer expressions.
    """
    if not any(t.kind=='id' and t.text.lower()=='length' for t in tokens):return set()
    from .records import field_spans
    result=allowed_members(tokens,path,project,include_length=True)
    module=Module(tokens,path)
    for definition in definitions(module):
        if definition['fields'] is None or 'length' not in definition['fields']:continue
        for names,first,end in field_spans(tokens,definition['start'],definition['end']):
            result.update(tokens[i].start for i in names if module.keys[i]=='length')
    return result
