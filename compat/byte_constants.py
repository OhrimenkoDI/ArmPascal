"""ASCII/code literals in directly declared module Byte-array constants.

Each initializer must contain exactly the declared number of simple values.
No implicit encoding, type-alias resolution, local-scope inference or padding.
"""
from .ascii import ordinal,replacement
from .capacities import CapacityConstants
from .callback_project import Module


def lower_byte_constants(tokens,path,project=None):
    from .frontend import CompatibilityError
    from .strings import declaration_names
    keys=[t.text.lower() for t in tokens];constants=CapacityConstants(tokens)
    module=Module(tokens,path);declared={keys[n] for n in module.declarations}
    for i,k in enumerate(keys):
        if k==':':declared.update(keys[n] for n in declaration_names(tokens,i))
    primitive_known='byte' not in declared
    for dependency,_ in module.imports:
        matches=[m for m in getattr(project,'modules',[]) if m.name==dependency and m.is_unit]
        if len(matches)!=1:primitive_known=False;continue
        owner=matches[0]
        if any(owner.keys[n]=='byte' and owner.public(n) for n in owner.declarations):primitive_known=False
    edits=[];handled=set();section=None;module_scope=True;record_depth=0
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP001',message)
    for i,key in enumerate(keys):
        if key=='record':record_depth+=1
        elif record_depth and key=='end':record_depth-=1
        if key=='implementation':module_scope=True;section=None
        elif key in ('function','procedure','begin'):module_scope=False
        if key in ('const','var','type'):section=key
        if not module_scope or record_depth or section!='const':continue
        if (key!='array' or i<2 or keys[i-1]!=':' or tokens[i-2].kind!='id'
                or i<3 or keys[i-3] not in ('const',';') or keys[i+1:i+2]!=['[']):continue
        close=next((j for j in range(i+2,len(keys)) if keys[j] in (']',';')),len(keys))
        if keys[close:close+5]!=[']','of','byte','=','(']:continue
        end=next((j for j in range(close+5,len(keys)) if keys[j]==';'),len(keys))
        if not any(t.kind=='literal' or t.text=='#' for t in tokens[close+5:end]):continue
        if not primitive_known:fail(i,'Byte initializer type is shadowed or its imported scope is unknown')
        if end==len(keys) or keys[end-1]!=')':fail(i,'Byte array constant requires one flat initializer')
        try:
            dots=keys.index('..',i+2,close)
            lo=constants.expression(i+2,dots);hi=constants.expression(dots+1,close)
            count=hi-lo+1
            if not 1<=count<=65534:raise ValueError('Byte array constant capacity must be 1..65534')
        except ValueError as exc:fail(i,'Byte array constant requires a bounded nonnegative explicit range: '+str(exc))
        pos=close+5;values=[];local_edits=[];local_handled=set()
        while pos<end-1:
            token=tokens[pos];parsed=ordinal(tokens,pos)
            if parsed is not None:
                value,stop=parsed
                local_edits.extend(replacement(tokens,pos,value,stop));local_handled.add(token.start)
            elif token.kind in ('number','hex'):
                try:value=int(token.text[1:],16) if token.text.startswith('$') else int(token.text,16 if token.kind=='hex' else 10)
                except ValueError:fail(pos,'Byte array constant requires literal byte values')
                if not 0<=value<=255:fail(pos,'Byte initializer value must be 0..255')
                stop=pos+1
            else:fail(pos,'Byte array constant supports single ASCII characters, #0..#255 and numeric byte values')
            values.append(value)
            if stop==end-1:pos=stop;break
            if keys[stop]!=',':fail(stop,'Byte initializer expressions and concatenation are not supported')
            pos=stop+1
            if pos==end-1:fail(stop,'Trailing comma in Byte initializer is not supported')
        if len(values)!=count:fail(i,'Byte initializer count must exactly match its declared range')
        edits.extend(local_edits);handled.update(local_handled)
    return edits,handled
