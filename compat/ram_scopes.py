"""Bounded lexical binding for directly declared scalar RAM objects.

Named top-level routines, unit prototypes, value/VAR parameters and locals.
Nested/procedural-type/method/operator bodies are rejected, never flattened.
This module does not interpret storage directives or generate machine code.
"""
from dataclasses import dataclass
from .records import parameter_regions
from .strings import declaration_names
from .scoped_aliases import declared_names


@dataclass(frozen=True)
class ScalarBinding:
    declaration: int
    kind: str | None
    storage: str | None
    scope: int


class ScalarScopes:
    def __init__(self, module, types, fail, *, callback_headers=()):
        self.module=module;self.types=types;self.fail=fail
        tokens=module.tokens;keys=module.keys
        self.owners=[0]*len(keys);self.bodies={};self.names={}
        from .barriers import lexical_barriers
        barriers = lexical_barriers(tokens) if 'asm' in keys else set()
        fields=set();depth=0
        for i,key in enumerate(keys):
            if key=='record':depth+=1
            if depth:fields.add(i)
            if key=='end' and depth:depth-=1
        if depth:fail(len(keys)-1,'Unbalanced record in RAM scalar scope analysis')
        self.fields=fields
        i=0
        while i<len(keys):
            # Only the callback adapter supplies prevalidated type headers.
            if i in callback_headers or i in fields or keys[i] not in ('procedure','function','operator'):
                i+=1;continue
            start=i
            if (keys[i]=='operator' or i+2>=len(keys) or tokens[i+1].kind!='id'
                    or keys[i+2] not in ('(',':',';')):
                fail(i,'RAM scalar scopes require named top-level procedures/functions; procedural types/methods/operators are not supported')
            # A header semicolon inside parentheses separates parameters.
            stack=[];header=None
            for j in range(i+2,len(keys)):
                key=keys[j]
                if key in ('(','['):stack.append(key)
                elif key in (')',']'):
                    if not stack or stack.pop()!=('(' if key==')' else '['):
                        fail(j,'Unbalanced RAM scalar routine header')
                elif key==';' and not stack:header=j;break
                elif key in ('begin','end','procedure','function','operator'):
                    fail(j,'Unsupported RAM scalar routine header')
            if header is None:fail(start,'Unterminated RAM scalar routine header')
            public=module.public(start)
            scope=start+1
            if public:
                end=header;body=None
            else:
                body=None
                for j in range(header+1,len(keys)):
                    if j in fields:continue
                    if keys[j] in ('procedure','function','operator','forward','external','assembler','asm'):
                        fail(j,'Nested/forward/external/assembler routines require separate RAM scalar scope verification')
                    if keys[j] in ('implementation','end'):
                        fail(j,'Missing RAM scalar routine body')
                    if keys[j]=='begin':body=j;break
                if body is None:fail(start,'Missing RAM scalar routine body')
                depth=1;end=None
                for j in range(body+1,len(keys)):
                    key=keys[j]
                    if key == 'asm' and tokens[j].start in barriers:
                        # Its END closes the instruction block, not the procedure.
                        depth += 1
                        continue
                    if key in ('procedure','function','operator','asm'):
                        fail(j,'Nested/assembler RAM scalar bodies are not supported')
                    if key in ('begin','case','try'):depth+=1
                    elif key=='end':depth-=1
                    if not depth:end=j;break
                if end is None or keys[end+1:end+2]!=[';']:
                    fail(start,'Unterminated RAM scalar routine body')
                self.bodies[scope]=(body,end)
            # Routine name is a declaration in its parent (module), not a local.
            for j in range(start+2,end+1):self.owners[j]=scope
            i=end+1
        regions=parameter_regions(tokens)
        declarations=declared_names(module)
        by_colon={}
        for i,key in enumerate(keys[:-2]):
            if key!=':' or i in fields:continue
            region=next((r for r in regions if r[0]<=i<r[1]),None)
            names=declaration_names(tokens,i)
            direct=types.get(keys[i+1]) if keys[i+2] in (';',')') else None
            for n in names:
                owner=self.owners[n];storage=None
                if region is not None:
                    # CONST/OUT/default values are deliberately not inferred.
                    if keys[region[0]]=='var' and names and region[0]+1==names[0]:storage='var-parameter'
                    elif names and region[0]==names[0]:
                        storage='value-parameter'
                else:
                    section=next((keys[j] for j in range(n-1,-1,-1)
                        if keys[j] in ('var','const','type','begin','end','implementation','procedure','function','operator')),None)
                    if section=='var' and (not owner or n<self.bodies.get(owner,(0,0))[0]):
                        storage='local' if owner else 'module'
                by_colon[n]=ScalarBinding(n,direct if storage else None,storage,owner)
        for n in declarations:
            if n in fields:continue
            binding=by_colon.get(n,ScalarBinding(n,None,None,self.owners[n]))
            self.names.setdefault(keys[n],[]).append(binding)

    def resolve(self, index):
        keys=self.module.keys;scope=self.owners[index]
        candidates=self.names.get(keys[index],[])
        local=[b for b in candidates if b.scope==scope] if scope else []
        visible=local or [b for b in candidates if b.scope==0 and b.declaration<index]
        if (len(visible)!=1 or visible[0].kind is None or visible[0].storage is None
                or visible[0].declaration>=index):
            self.fail(index,'RAM bit expression needs one visible directly declared scalar; types/constants, missing or ambiguous bindings are not storage')
        b=visible[0]
        if scope and scope not in self.bodies:
            self.fail(index,'RAM bit expressions are not allowed in routine prototypes')
        if scope and index<=self.bodies[scope][0]:
            self.fail(index,'RAM bit expression is outside a routine executable body')
        return b
