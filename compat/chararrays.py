"""Direct legacy Char buffers, with explicit guards on scalar element semantics."""
from .capacities import CapacityConstants


def char_arrays(tokens):
    keys=[t.text.lower() for t in tokens]
    constants=CapacityConstants(tokens)
    found={}
    for i,key in enumerate(keys):
        if key!='array':continue
        of=next((j for j in range(i+1,len(tokens)) if keys[j] in ('of',';','end')),len(tokens))
        if of+1>=len(tokens) or keys[of:of+2]!=['of','char']:continue
        try:
            lower=0
            dots=next((j for j in range(i+2,of) if keys[j]=='..'),None)
            if dots is not None:
                close=of-1
                if keys[i+1]!='[' or keys[close]!=']':raise ValueError('Unclosed Char range')
                lower=constants.expression(i+2,dots)
                upper=constants.expression(dots+1,close)
                if upper<lower:raise ValueError('Descending Char range')
                capacity=upper-lower+1
                if capacity>65534:raise ValueError('Char capacity exceeds 65534')
            else:capacity,close=constants.string_capacity(i)
            if close+1!=of:capacity=None
        except ValueError:capacity=None;lower=None
        found[i]=(capacity,of+1,lower)
    return found


def char_alias_candidates(tokens):
    keys=[t.text.lower() for t in tokens];positions=char_arrays(tokens)
    result=[]
    for i in range(2,len(tokens)-2):
        if keys[i]!='=' or tokens[i-1].kind!='id' or keys[i-2] not in ('type',';'):continue
        end=next((j for j in range(i+1,len(tokens)) if keys[j]==';'),len(tokens))
        if i+1 in positions:
            capacity,close,lower=positions[i+1]
            descriptor=(capacity,lower) if capacity is not None and close==end-1 else None
            result.append((i-1,i+1,end,descriptor,None))
        elif end==i+2 and tokens[i+1].kind=='id':
            result.append((i-1,i+1,end,None,keys[i+1]))
    return result


def resolve_char_aliases(token_sets,initial=()):
    candidates=[(tokens[n].text.lower(),descriptor,parent) for tokens in token_sets
                for n,start,end,descriptor,parent in char_alias_candidates(tokens)]
    candidates += [(name,descriptor,None) for name,descriptor in dict(initial).items()]
    names={name for name,descriptor,parent in candidates if parent is None}
    while True:
        expanded=names|{name for name,descriptor,parent in candidates if parent in names}
        if expanded==names:break
        names=expanded
    values={name:set() for name in names}
    for name,descriptor,parent in candidates:
        if name in names and parent is None:values[name].add(descriptor)
        elif name in names and parent not in names:values[name].add(None)
    while True:
        changed=False
        for name,descriptor,parent in candidates:
            if name not in names or parent not in names:continue
            merged=values[name]|values[parent]
            if merged!=values[name]:values[name]=merged;changed=True
        if not changed:break
    return {name:next(iter(value)) if len(value)==1 else None for name,value in values.items()}


def validate_index(tokens,index):
    keys=[t.text.lower() for t in tokens]
    if index+3>=len(tokens) or tokens[index+2].kind not in ('id','number','hex') or keys[index+3]!=']':
        raise ValueError('Char buffer indexing requires one simple index')
    end=index+3
    # Explicit BYTE(...) retains the caller's requested ordinal conversion.
    if index>=2 and keys[index-2:index]==['byte','('] and end+1<len(tokens) and keys[end+1]==')':
        return
    if end+3<len(tokens) and keys[end+1]==':=' and keys[end+3] in (';','end','else'):
        value=tokens[end+2]
        if value.kind in ('number','hex'):
            number=int(value.text[1:] if value.text.startswith('$') else value.text[2:],16) if value.kind=='hex' else int(value.text)
            if 0<=number<=255:return
    raise ValueError('Char buffer elements support only BYTE(buffer[index]) reads and constant byte stores; implicit Char arithmetic is unverified')


def simple_char_cast(tokens,start,end):
    """One explicit Char cast of a scalar or simply indexed value, no arithmetic."""
    keys=[t.text.lower() for t in tokens]
    if start+3>=end or keys[start:start+2]!=['char','('] or keys[end-1]!=')':return False
    inner=tokens[start+2:end-1]
    if len(inner)==1:return inner[0].kind in ('id','number','hex')
    return (len(inner)==4 and inner[0].kind=='id' and inner[1].text=='[' and
            inner[2].kind in ('id','number','hex') and inner[3].text==']')


def casted_element_stores(tokens,variables):
    """Keep the explicit Char conversion, then store its ordinal in byte storage."""
    keys=[t.text.lower() for t in tokens];edits=[];allowed=set()
    for i,key in enumerate(keys):
        if key not in variables or not variables[key].character_array:continue
        if i+6>=len(tokens) or keys[i+1]!='[' or keys[i+3:i+5]!=[']',':=']:continue
        if tokens[i+2].kind not in ('id','number','hex'):continue
        end=next((j for j in range(i+5,len(tokens)) if keys[j] in (';','end','else')),len(tokens))
        if not simple_char_cast(tokens,i+5,end):continue
        edits.extend([(tokens[i+5].start,tokens[i+5].start,'System.Byte('),
                      (tokens[end-1].end,tokens[end-1].end,')')])
        allowed.add(i)
    return edits,allowed
