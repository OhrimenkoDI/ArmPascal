"""Preserve AnsiChar storage; explicitly encode literals and string byte stores.

Direct variables only. Arithmetic, pointers, compound fields and ambiguous names
are rejected instead of replacing all Char types with Byte.
"""
from .ascii import ordinal


def lower_characters(tokens,strings,path):
    from .frontend import CompatibilityError
    from .strings import declaration_names
    from .records import parameter_regions
    keys=[t.text.lower() for t in tokens]
    regions=parameter_regions(tokens)
    declarations=set();chars=set();other=set();record_depth=0
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP017',message)
    for i,key in enumerate(keys):
        if key=='record':record_depth+=1
        if key=='end' and record_depth:record_depth-=1
        if key!=':' or i+1>=len(tokens):continue
        names=declaration_names(tokens,i)
        if not names:continue
        is_char=(keys[i+1]=='char' and i+2<len(tokens) and keys[i+2]==';' and
                 not record_depth and not any(a<=i<b for a,b,var in regions) and
                 next((keys[k] for k in range(names[0]-1,-1,-1)
                       if keys[k] in ('var','const','type','begin','implementation','end','function','procedure')),None)=='var')
        if is_char:
            chars.update(keys[n] for n in names)
            declarations.update(names)
        else:other.update(keys[n] for n in names)
    if not chars:return [],set()
    if chars & other:fail(next(i for i,k in enumerate(keys) if k in chars & other),'Char name has another declaration; scope is ambiguous')
    if any(k in ('with','class','object') for k in keys):fail(next(i for i,k in enumerate(keys) if k in chars),'Char variables in WITH/object/class modules need a full scope checker')
    edits,handled,used=[],set(),set()
    relations={'=','<>','<','>','<=','>='}
    ends={')','then','do','and','or',';','end','else'}
    starts={'(',':=','if','while','until','and','or'}
    def encode(start,value,end):
        edits.append((tokens[start].start,tokens[start].end,f'System.AnsiChar({value})'))
        edits.extend((t.start,t.end,'') for t in tokens[start+1:end])
        handled.add(tokens[start].start)
    for i,key in enumerate(keys):
        if key not in chars or i in declarations or i in used:continue
        before=keys[i-1] if i else '';after=keys[i+1] if i+1<len(tokens) else ''
        if before=='.':fail(i,'Qualified Char variable access is not supported')
        if after==':=':
            stop=next((j for j in range(i+2,len(tokens)) if keys[j] in (';','end','else')),len(tokens))
            parsed=ordinal(tokens,i+2) if i+2<len(tokens) else None
            if parsed is not None and parsed[1]==stop:
                encode(i+2,*parsed);continue
            # Preserve type checking for a Char variable or function result. In
            # particular an imported Byte-returning routine is not silently cast.
            rhs=keys[i+2:stop]
            if (len(rhs)==1 and tokens[i+2].kind=='id') or (
                    len(rhs)==3 and tokens[i+2].kind=='id' and rhs[1:]==['(',')']):
                if keys[i+2] in chars:used.add(i+2)
                continue
            fail(i,'Char assignment requires one literal, variable or no-argument function result')
        if i>=2 and keys[i-2] in ('byte','sizeof') and before=='(' and after==')':continue
        if after in relations and before in starts:
            parsed=ordinal(tokens,i+2) if i+2<len(tokens) else None
            if parsed is not None and parsed[1]<len(tokens) and keys[parsed[1]] in ends:
                encode(i+2,*parsed);continue
            if i+3<len(tokens) and keys[i+2] in chars and keys[i+3] in ends:
                used.add(i+2);continue
        if before in relations and after in ends:
            found=False
            for start in [i-2,i-3]:
                if start<1:continue
                parsed=ordinal(tokens,start)
                if parsed is not None and parsed[1]==i-1 and keys[start-1] in starts:
                    encode(start,*parsed);found=True;break
            if found:continue
        if i>=5 and keys[i-1]==':=' and keys[i-2]==']' and keys[i-4]=='[' and keys[i-5] in strings and after in (';','end','else'):
            if not strings[keys[i-5]].character_array and tokens[i-3].kind in ('id','number','hex'):
                edits.append((tokens[i].start,tokens[i].end,'System.Byte('+tokens[i].text+')'));continue
        fail(i,'Char use requires a literal comparison, byte/SizeOf read, or direct string-element store; arithmetic/addresses/calls are unverified')
    return edits,handled
