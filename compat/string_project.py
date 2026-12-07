"""Direct USES visibility for bounded exported string/Char storage.

No type is inferred from the project's flat union of string names. Aliased
storage, fields and local shadowing remain explicitly outside this boundary.
"""
from dataclasses import dataclass
from .callback_project import Module


@dataclass(frozen=True)
class Storage:
    capacity: int
    character_array: bool = False
    lower_bound: int = 0
    readonly: bool = False


def exported_storage(module):
    from .strings import declaration_names
    from .capacities import CapacityConstants
    from .chararrays import char_arrays
    keys=module.keys;tokens=module.tokens;result={}
    constants=CapacityConstants(tokens);arrays=char_arrays(tokens)
    depth=0
    for i,key in enumerate(keys[:-1]):
        if key=='record':depth+=1
        elif key=='end' and depth:depth-=1
        if depth or key!=':' or not module.public(i):continue
        names=declaration_names(tokens,i)
        if not names or not all(n in module.declarations for n in names):continue
        section=next((keys[k] for k in range(names[0]-1,-1,-1)
            if keys[k] in ('var','const','type','begin','end','procedure','function')),None)
        if section not in ('var','const'):continue
        j=i+1
        if keys[j]!='string' and j not in arrays:continue
        descriptor=None
        try:
            if keys[j]=='string':
                capacity,end=constants.string_capacity(j)
                expected='=' if section=='const' else ';'
                if keys[end+1]==expected:descriptor=Storage(capacity,readonly=section=='const')
            elif section=='var':
                capacity,end,lower=arrays[j]
                if capacity is not None and keys[end+1]==';':descriptor=Storage(capacity,True,lower)
        except (ValueError,IndexError):pass
        for n in names:result.setdefault(keys[n],[]).append((n,descriptor))
    return result


class StringProject:
    def __init__(self,sources,paths):
        from .frontend import tokenize
        self.modules=[Module([t for t in tokenize(s,str(p)) if t.kind not in ('space','comment')],str(p))
                      for s,p in zip(sources,paths)]
        self.exports={id(m):exported_storage(m) for m in self.modules}

    def context(self,tokens,path):
        from .frontend import CompatibilityError
        from .strings import declaration_names
        local=Module(tokens,path);keys=local.keys
        seen={t.text.lower() for t in tokens if t.kind=='id'}
        candidates={};declarations={}
        def fail(index,message):raise CompatibilityError(path,tokens[index],'MP016',message)
        for dependency,position in local.imports:
            owners=[m for m in self.modules if m.is_unit and m.name==dependency]
            if len(owners)>1:
                if any(seen & self.exports[id(m)].keys() for m in owners):
                    fail(position,'Duplicate source unit names make imported string storage ambiguous')
                continue
            if not owners:continue
            owner=owners[0]
            available=local.tokens[local.boundary].start if local.is_unit and not local.public(position) else 0
            for index in owner.declarations:
                if owner.public(index):declarations.setdefault(owner.keys[index],set()).add((owner.name,index))
            for name,bindings in self.exports[id(owner)].items():
                for index,descriptor in bindings:
                    item=(owner.name,index,descriptor,available)
                    if item not in candidates.setdefault(name,[]):candidates[name].append(item)
        # Formal parameter names are not exports, but ARE local shadowing.
        local_names={keys[n] for n in local.declarations}
        for i,key in enumerate(keys):
            if key==':':local_names.update(keys[n] for n in declaration_names(tokens,i))
        result={}
        for name,bindings in candidates.items():
            positions=[i for i,t in enumerate(tokens) if t.kind=='id' and keys[i]==name]
            if not positions:continue
            if name in local_names:fail(positions[0],'Imported string storage is shadowed by a local declaration')
            distinct={(owner,index,descriptor) for owner,index,descriptor,available in bindings}
            if len(distinct)!=1 or len(declarations.get(name,()))!=1:
                fail(positions[0],'Imported string storage has conflicting visible declarations')
            owner,index,descriptor=next(iter(distinct))
            if descriptor is None:fail(positions[0],'Imported string storage requires a supported direct declaration and capacity')
            available=min(item[3] for item in bindings)
            for pos in positions:
                if tokens[pos].start<available:fail(pos,'Implementation string import is not visible in the interface')
                if pos and keys[pos-1]=='.':fail(pos,'Qualified imported string storage is not supported')
            result[name]=descriptor
        if result:
            scope=next((i for i,key in enumerate(keys) if key in ('with','class','object')),None)
            if scope is not None:fail(scope,'Imported string storage in WITH/object/class scopes is not supported')
        return result
