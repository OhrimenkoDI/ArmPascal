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
            capacity,close=constants.string_capacity(i)
            if close+1!=of:capacity=None
        except ValueError:capacity=None
        found[i]=(capacity,of+1)
    return found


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
