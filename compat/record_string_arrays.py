"""Resolve direct arrays of records before lowering their bounded string fields."""

from .callback_project import Module
from .capacities import CapacityConstants
from .ram_scopes import ScalarScopes
from .records import record_definitions
from .with_scopes import structured_with_end


class RecordStringArrays:
    def __init__(self, tokens, path, project, definitions, aliases, char_aliases,
                 string_arrays, approved_with):
        self.module=Module(tokens,path)
        self.project=project
        self.types={id(self.module):definitions}
        self.aliases=aliases
        self.char_aliases=char_aliases
        self.string_arrays=string_arrays
        self.constants=CapacityConstants(tokens)
        self.cached={}
        self.export_declarations={}
        self.scopes=None
        self.with_ranges=[(i,structured_with_end(tokens,self.module.keys,i,approved_with))
                          for i,key in enumerate(self.module.keys) if key=='with']

    @staticmethod
    def unresolved(_index, _message):
        raise ValueError

    def bindings(self):
        if self.scopes is None:
            types={kind:kind for kind in ('byte','word','integer','longint','dword','longword')}
            self.scopes=ScalarScopes(self.module,types,self.unresolved)
        return self.scopes

    def shape(self, module, declaration):
        cache_key=id(module),declaration
        if cache_key in self.cached:
            return self.cached[cache_key]
        result=self.declared_shape(module,declaration)
        self.cached[cache_key]=result
        return result

    def declared_shape(self, module, declaration):
        keys=module.keys
        colon=declaration+1
        while keys[colon:colon+1]==[',']:
            colon+=2
        if (keys[colon:colon+3]!=[':','array','[']
                or keys[colon+4:colon+5]!=['..'] or keys[colon+6:colon+8]!=[']','of']
                or keys[colon+9:colon+10]!=[';']):
            return None
        section=next((key for key in reversed(keys[:declaration])
                      if key in ('var','type','const','begin','end','procedure','function')),None)
        if section!='var':
            return None
        bounds=[keys[colon+3],keys[colon+5]]
        if not all(bound.isascii() and bound.isdecimal() for bound in bounds):
            return None
        kind=keys[colon+8]
        fields=self.declared_record(module,kind,declaration)
        if fields is None:
            return None
        return kind,int(bounds[0]),int(bounds[1]),fields

    def declared_record(self, module, kind, declaration):
        if id(module) not in self.types:
            self.types[id(module)]=record_definitions(module.tokens,self.aliases,self.char_aliases,
                                                     string_arrays=self.string_arrays)
        candidates=[record for record in self.types[id(module)] if record['name']==kind
                    and record['end']<declaration]
        if len(candidates)!=1:
            return None
        if module is not self.module and not module.public(candidates[0]['start']):
            return None
        return candidates[0]['fields']

    def public_names(self, owner):
        if id(owner) not in self.export_declarations:
            depth=0
            declarations=set(owner.declarations)
            result={}
            for i,key in enumerate(owner.keys[:owner.boundary]):
                if key=='record':
                    depth+=1
                elif key=='end' and depth:
                    depth-=1
                if not depth and i in declarations:
                    result.setdefault(key,[]).append(i)
            self.export_declarations[id(owner)]=result
        return self.export_declarations[id(owner)]

    def imports(self, root, position):
        if self.project is None:
            return []
        modules={id(owner):owner for name,index in self.module.imports
                 if not self.module.public(position) or self.module.public(index)
                 for owner in self.project.modules if owner.is_unit and owner.name==name}
        return [(owner,n) for owner in modules.values() for n in self.public_names(owner).get(root,())]

    def binding(self, root, position):
        if any(start<position and (end is None or position<end) for start,end in self.with_ranges):
            return None
        try:
            scopes=self.bindings()
        except ValueError:
            return None
        scope=scopes.owners[position]
        candidates=scopes.names.get(root,())
        own=[entry for entry in candidates if entry.scope==scope] if scope else []
        local=own or [entry for entry in candidates if entry.scope==0]
        if local:
            if len(local)!=1 or local[0].declaration>=position or local[0].storage not in ('local','module'):
                return None
            return self.module,local[0].declaration
        imports=self.imports(root,position)
        return imports[0] if len(imports)==1 else None

    def lookup(self, root, position, index):
        binding=self.binding(root,position)
        if binding is None:
            return None
        shape=self.shape(*binding)
        if shape is None:
            return None
        kind,lower,upper,fields=shape
        try:
            if self.module.tokens[index].kind=='id':
                self.bindings().resolve(index)
            elif not lower<=self.constants.expression(index,index+1)<=upper:
                return None
        except ValueError:
            return None
        return kind,fields

    def imported_record(self, root, position):
        binding=self.binding(root,position)
        if binding is None or binding[0] is self.module:
            return None
        module,declaration=binding
        keys=module.keys
        colon=declaration+1
        while keys[colon:colon+1]==[',']:
            colon+=2
        if keys[colon:colon+1]!=[':'] or keys[colon+2:colon+3]!=[';']:
            return None
        section=next((key for key in reversed(keys[:declaration])
                      if key in ('var','type','const','begin','end','procedure','function')),None)
        if section!='var':
            return None
        kind=keys[colon+1]
        fields=self.declared_record(module,kind,declaration)
        return (kind,fields) if fields is not None else None
