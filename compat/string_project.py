"""Direct USES visibility for bounded exported string/Char storage.

Resolve named fixed strings in their declaring unit. No type is inferred
from the project's flat union of string names.
"""
from dataclasses import dataclass
from .callback_project import Module


@dataclass(frozen=True)
class Storage:
    capacity: int
    character_array: bool = False
    lower_bound: int = 0
    readonly: bool = False
    inferred_literal: bool = False


def length_arguments(module):
    keys, tokens = module.keys, module.tokens
    return {keys[i+2] for i in range(1,len(keys)-3)
            if keys[i:i+2]==['length','('] and keys[i+3]==')'
            and keys[i-1] not in ('.','@') and tokens[i+2].kind=='id'}


def named_literals(module, requested):
    """Untyped module constants promoted only for a direct Length use."""
    from .literals import constant_string
    if not requested:
        return []
    keys, tokens = module.keys, module.tokens
    result = []
    in_const = False
    for i, key in enumerate(keys[:-2]):
        if key in ('procedure','function','operator','begin'):
            if not module.public(i):
                # Private bodies can introduce local CONST declarations. The
                # interface, if any, has already been scanned at this point.
                break
            in_const = False
        if key in ('implementation','type','var','uses'):
            in_const = False
        if key == 'const':
            in_const = True
        if not (in_const and key in requested and i and keys[i-1] in ('const',';')
                and tokens[i].kind=='id' and keys[i+1]=='='):
            continue
        stop = next((j for j in range(i+2,len(keys)) if keys[j]==';'),len(keys))
        expression = tokens[i+2:stop]
        if stop == len(keys) or not any(t.kind=='literal' for t in expression):
            continue
        try:
            value = constant_string(expression,discard_null_codes=True)
        except ValueError:
            continue
        if len(value) >= 2:
            result.append((i,stop,value))
    return result


def public_string_types(module):
    """Fixed-string type names from a unit interface and its preceding local aliases."""
    from .const_pointers import enum_declarations
    from .strings import alias_candidates

    keys = module.keys
    declarations = {}
    for index in set(module.declarations) | enum_declarations(module):
        if module.public(index):
            declarations.setdefault(keys[index], set()).add(index)

    result = {}
    sections = {'type','const','var','procedure','function','uses','implementation'}
    for index, _, _, capacity, parent in alias_candidates(module.tokens):
        name = keys[index]
        if declarations.get(name)!={index}:
            continue
        section = next((key for key in reversed(keys[:index]) if key in sections),None)
        if section!='type':
            continue
        if parent is not None:
            if parent not in result:
                continue
            capacity = result[parent][1]
        result[name] = index, capacity
    return result


def exported_storage(module, literals=()):
    from .strings import declaration_names
    from .capacities import CapacityConstants
    from .chararrays import char_arrays
    keys=module.keys;tokens=module.tokens;result={}
    constants=CapacityConstants(tokens);arrays=char_arrays(tokens)
    named=public_string_types(module) if module.is_unit else {}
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
        alias = named.get(keys[j]) if section=='var' else None
        if keys[j]!='string' and j not in arrays and alias is None:continue
        descriptor=None
        try:
            if keys[j]=='string':
                capacity,end=constants.string_capacity(j)
                expected='=' if section=='const' else ';'
                if keys[end+1]==expected:descriptor=Storage(capacity,readonly=section=='const')
            elif section=='var' and j in arrays:
                capacity,end,lower=arrays[j]
                if capacity is not None and keys[end+1]==';':descriptor=Storage(capacity,True,lower)
            elif alias is not None:
                position,capacity = alias
                modifiers = {'absolute','volatile','sfr','external','far','section'}
                if (position<j and capacity is not None and keys[j+1:j+2]==[';']
                        and not modifiers.intersection(keys[j+2:j+3])):
                    descriptor=Storage(capacity)
        except (ValueError,IndexError):pass
        for n in names:result.setdefault(keys[n],[]).append((n,descriptor))
    for index, _, value in literals:
        if module.public(index):
            result.setdefault(keys[index],[]).append((index,Storage(len(value),readonly=True,inferred_literal=True)))
    return result


class StringProject:
    def __init__(self,sources,paths):
        from .frontend import tokenize
        self.modules=[Module([t for t in tokenize(s,str(p)) if t.kind not in ('space','comment')],str(p))
                      for s,p in zip(sources,paths)]
        self.literal_constant_units = {}
        self.literal_use_starts = None
        self.literal_imports = {}
        for module in self.modules:
            arguments = length_arguments(module)
            for name, _ in module.imports:
                self.literal_imports.setdefault(name,set()).update(arguments)
        self.exports = {id(m):exported_storage(m,self.literals(m)) for m in self.modules}

    def literals(self,module):
        local_arguments = length_arguments(module)
        imported_arguments = self.literal_imports.get(module.name,set()) if module.is_unit else set()
        return [(index,end,value) for index,end,value in named_literals(module,local_arguments | imported_arguments)
                if module.keys[index] in local_arguments or module.public(index)]

    def context(self,tokens,path,*,approved_with=None):
        from .frontend import CompatibilityError
        from .strings import declaration_names
        from .with_scopes import structured_with_end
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
        inferred_names={name for name,bindings in candidates.items() if any(item[2] is not None and item[2].inferred_literal for item in bindings)}
        if seen & inferred_names:
            from .const_pointers import enum_declarations
            local_names.update({keys[n] for n in enum_declarations(local)} & inferred_names)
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
            for i,key in enumerate(keys):
                if key in ('class','object'):
                    fail(i,'Imported string storage in object/class scopes is not supported')
                if key!='with':
                    continue
                end=structured_with_end(tokens,keys,i,approved_with)
                if end is None:
                    fail(i,'Imported string storage requires a structured WITH Name DO BEGIN ... END scope')
                for pos in range(i+1,end):
                    if tokens[pos].kind=='id' and keys[pos] in result:
                        fail(pos,'Imported string storage in a WITH target or body may be shadowed')
        return result
