"""Terminal Char concatenation with a constant prefix or a self append."""

from .byte_constants import declared_byte_array_bounds
from .capacities import CapacityConstants
from .char_value_parameters import arithmetic_index
from .chararrays import simple_char_cast
from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .record_members import has_storage_modifier
from .concat import encode_literal
from .literals import constant_string
from .scoped_aliases import declared_names
from .sbit_bindings import named_with_scopes, public_names


ORDINALS={'byte','word','dword','short','integer','longint'}


class StringTailChar:
    def __init__(self, module, project, approved_with):
        self.module=module
        self.project=project
        self.byte_scope=None
        self.with_ranges=named_with_scopes(module,approved_with)
        self.names={}
        for i in declared_names(module):
            self.names.setdefault(module.keys[i],set()).add(i)
        self.imports=[owner for owner in getattr(project,'modules',()) if owner.is_unit
                      and any(owner.name==name for name,_ in module.imports)]
        self.foreign=set().union(*(public_names(owner) for owner in self.imports))
        self.import_bindings={}
        self.array_scopes=None

    def indexed_byte_cast(self, first, last):
        keys,tokens=self.module.keys,self.module.tokens
        source, start, stop = first+2, first+4, last-2
        if (start>=stop or tokens[source].kind!='id' or keys[source+1]!='['
                or keys[stop]!=']' or not arithmetic_index(tokens[start:stop])):
            return False
        if self.array_scopes is None:
            self.array_scopes = self.byte_array_scopes()
        scopes, arrays = self.array_scopes
        if scopes is None:
            return False
        try:
            binding = scopes.resolve(source)
            if binding.kind not in arrays or has_storage_modifier(self.module,binding.declaration):
                return False
            declaration, bounds = arrays[binding.kind]
            if declaration>=binding.declaration or scopes.owners[declaration] not in (0,binding.scope):
                return False
            names = [i for i in range(start,stop) if tokens[i].kind=='id']
            if names:
                return all(scopes.resolve(i).kind in ORDINALS for i in names)
            index = CapacityConstants(tokens).expression(start,stop)
            return bounds[0]<=index<=bounds[1]
        except ValueError:
            return False

    def byte_array_scopes(self):
        keys=self.module.keys
        protected = {'byte','char','system'}
        enums = {keys[i] for i in enum_declarations(self.module)}
        if protected.intersection(set(self.names) | self.foreign | enums):
            return None, {}
        arrays = {}
        for name, declarations in self.names.items():
            if len(declarations)!=1 or name in self.foreign or name in enums:
                continue
            declaration, = declarations
            if keys[declaration+1:declaration+2]!=['=']:
                continue
            bounds = declared_byte_array_bounds(self.module,declaration)
            if bounds is not None:
                arrays[name] = declaration, bounds
        if not arrays:
            return None, {}

        def unsupported(_index, _message):
            raise ValueError

        types = {name:name for name in ORDINALS | arrays.keys()}
        try:
            return ScalarScopes(self.module,types,unsupported),arrays
        except ValueError:
            return None, {}

    @staticmethod
    def directly_declared(module, index, array):
        keys=module.keys
        if keys[index-1] in ('function','procedure','operator'):
            return False
        end=index+1
        while keys[end:end+1]==[',']:
            end+=2
        if keys[end:end+1]!=[':']:
            return False
        if array:
            return keys[end+1:end+2]==['array']
        return keys[end+1] in ORDINALS and keys[end+2:end+3] in ([';'],[')'])

    def pure_cast(self, first, last):
        module=self.module
        keys,tokens=module.keys,module.tokens
        for i in range(first+2,last-1):
            if tokens[i].kind!='id':
                continue
            name=keys[i]
            declarations=self.names.get(name,())
            if i==first+2 and keys[i:i+2]==['byte','('] and not declarations and name not in self.foreign:
                continue
            array=keys[i+1:i+2]==['[']
            if declarations:
                if not all(self.directly_declared(module,index,array) for index in declarations):
                    return False
                continue
            if name not in self.import_bindings:
                self.import_bindings[name]=[(owner,index) for owner in self.imports
                    for index in set(owner.declarations) if owner.keys[index]==name and owner.public(index)]
            imports=self.import_bindings[name]
            if len(imports)!=1 or not self.directly_declared(*imports[0],array):
                return False
        return True

    def numeric_byte_sum(self, call, end):
        tokens = self.module.tokens
        name = self.module.keys[call]
        if end-call!=6 or name in self.names or name in self.foreign or self.module.name==name:
            return False
        literal, operator, variable = tokens[call+2:call+5]
        if (literal.kind!='number' or not literal.text.isascii() or len(literal.text)>3
                or int(literal.text)>255 or operator.text!='+' or variable.kind!='id'):
            return False
        if self.byte_scope is None:
            from .ascii import byte_sum_scope
            self.byte_scope = byte_sum_scope(self.module,self.project) or False
        if not self.byte_scope:
            return False
        scopes, _ = self.byte_scope
        try:
            return scopes.resolve(call+4).kind=='byte'
        except ValueError:
            return False

    def local_char_function(self, name, call, arity=1):
        keys, tokens = self.module.keys, self.module.tokens
        declarations = self.names.get(name, ())
        if (len(declarations)!=1 or arity not in (1, 2) or name in self.foreign
                or 'char' in self.names or 'char' in self.foreign):
            return False
        index, = declarations
        if index>=call or keys[index-1:index]!=['function'] or keys[index+1:index+2]!=['(']:
            return False
        start = index+2
        for parameter in range(arity):
            separator = ')' if parameter==arity-1 else ';'
            if (start+3>=len(keys) or tokens[start].kind!='id' or keys[start+1]!=':'
                    or keys[start+2] not in ORDINALS or keys[start+3]!=separator):
                return False
            start += 4
        return keys[start:start+3] == [':','char',';']

    def element_store(self, index, variable):
        '''Restore the ordinal byte when a fixed string receives a local Char call.'''
        keys, tokens = self.module.keys, self.module.tokens
        call = index+5
        if (variable.readonly or variable.parameter or variable.capacity is None
                or tokens[index+2].kind != 'number' or not keys[index+2].isdecimal()
                or len(keys[index+2]) > 5 or int(keys[index+2]) >= variable.capacity
                or keys[index-1] not in ('begin',';','then','else','do','repeat',':')
                or self.with_ranges is None or any(a<=index<=b for a,b in self.with_ranges)
                or not self.local_char_function(keys[call],call)
                or 'system' in self.names or 'system' in self.foreign):
            return []
        routine, = self.names[keys[call]]
        if keys[routine+4] != 'byte':
            return []
        arg = call+2
        close = arg+1
        if keys[close:close+1] == ['shr']:
            if close+1 >= len(keys) or keys[close+1] not in ('0','1','2','3','4','5','6','7'):
                return []
            close += 2
        if (close+1 >= len(keys) or keys[close] != ')' or keys[close+1] not in (';','end','else')
                or tokens[arg].kind != 'id'):
            return []
        if self.byte_scope is None:
            from .ascii import byte_sum_scope
            self.byte_scope = byte_sum_scope(self.module,self.project) or False
        if not self.byte_scope:
            return []
        scopes, _ = self.byte_scope
        try:
            if scopes.resolve(arg).kind != 'byte' or routine not in scopes.bodies:
                return []
        except ValueError:
            return []
        return [(tokens[call].start,tokens[call].start,'System.Byte('),
                (tokens[close].end,tokens[close].end,')')]

    def edits(self, start, stop, destination, variable, resolve_name, result_snapshots=None):
        keys,tokens=self.module.keys,self.module.tokens
        if variable.parameter or variable.capacity is None or stop-start<5:
            return None
        if self.with_ranges is None or any(first<=start<=last for first,last in self.with_ranges):
            return None
        depth=0
        separators=[]
        for i in range(start,stop):
            key=keys[i]
            if key in ('(','['):
                depth+=1
            elif key in (')',']'):
                depth-=1
            elif not depth and key=='+':
                separators.append(i)
        if not separators:
            return None
        preserve=keys[start]==keys[destination] and keys[start+1:start+2]==['+']
        candidates=[]
        numeric_calls=set()
        for plus,end in zip(separators,[*separators[1:],stop]):
            call=plus+1
            if end-call<4 or keys[call+1]!='(' or keys[end-1]!=')':
                continue
            if keys[call] in ('char','chr') and self.numeric_byte_sum(call,end):
                numeric_calls.add(call)
                candidates.append((plus,end))
            elif keys[call]=='char':
                if ('char' not in self.names and 'char' not in self.foreign
                        and ((simple_char_cast(tokens,call,end) and (not preserve or self.pure_cast(call,end)))
                             or self.indexed_byte_cast(call,end))):
                    candidates.append((plus,end))
            elif keys[call]!='chr' and ((not preserve or result_snapshots is not None) and (preserve or end==stop)
                  and end-call==4
                  and tokens[call+2].kind in ('id','number','hex')
                  and self.local_char_function(keys[call],call)):
                candidates.append((plus,end))
        if len(candidates)!=1:
            return None
        (plus,end),=candidates
        call=plus+1
        prefix_start=start+2 if preserve else start
        try:
            prefix=constant_string(tokens[prefix_start:plus],allow_single_code=True,resolve_name=resolve_name) if prefix_start<plus else ''
            suffix=constant_string(tokens[end+1:stop],allow_single_code=True,resolve_name=resolve_name) if end<stop else ''
        except ValueError:
            return None
        if len(prefix)+len(suffix)+1>variable.capacity:
            raise ValueError('Constant fragments and Char exceed destination capacity')
        args=f',{encode_literal(prefix)},System.Byte('
        before='MikroStrings.__APCTailChar('
        after=f'),{encode_literal(suffix)},{str(preserve)})'
        edits=[]
        if call in numeric_calls:
            args=f',{encode_literal(prefix)},'
            after=f',{encode_literal(suffix)},{str(preserve)})'
            edits.append((tokens[call].start,tokens[call].end,'System.Byte'))
        if preserve and keys[call] not in ('char','chr'):
            allocation=result_snapshots().allocate(destination,variable.capacity)
            if allocation is None:
                return None
            name,declaration=allocation
            if declaration is not None:
                edits.append(declaration)
            target=tokens[destination].text
            before=(f'begin MikroStrings.MikroStringCopy({name},{target}); '
                    f'MikroStrings.__APCTailChar({name}')
            edits.append((tokens[destination].start,tokens[destination].end,''))
            after+=f'; MikroStrings.MikroStringCopy({target},{name}) end'
        edits.extend(((tokens[destination].start,tokens[destination].start,before),
                      (tokens[destination+1].start,tokens[destination+1].end,args),
                      (tokens[end-1].end,tokens[end-1].end,after)))
        consumed=[*tokens[start:call],*tokens[end:stop]]
        edits.extend((token.start,token.end,'') for token in consumed)
        allowed={token.start for token in consumed if token.kind=='literal' or token.text=='#'}
        return edits,allowed
