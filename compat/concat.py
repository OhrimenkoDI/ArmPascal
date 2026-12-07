"""Lower bounded, side-effect-free variable string concatenation."""
from .literals import constant_string


def concat_parts(tokens,variables,destination_capacity):
    parts=[]
    first=0
    separators=[]
    for i,token in enumerate(tokens):
        if token.text=='+':
            parts.append(tokens[first:i]);separators.append(token);first=i+1
    parts.append(tokens[first:])
    if not 2<=len(parts)<=16:raise ValueError('Variable concatenation requires 2..16 simple parts')
    edits=[(t.start,t.end,',') for t in separators]
    allowed,used=set(),set()
    literal_length=0
    for part in parts:
        if not part:raise ValueError('Empty concatenation operand')
        if len(part)==1 and part[0].kind=='id' and part[0].text.lower() in variables:
            token=part[0]
            variable=variables[token.text.lower()]
            if variable.capacity is None or not 1<=variable.capacity<=255:
                raise ValueError('Concatenation inputs require fixed string capacity 1..255; unsized native inputs are unsafe')
            edits.extend([(token.start,token.start,'__APCConcatSource('),(token.end,token.end,')')])
            used.add(token.start)
        else:
            value=constant_string(part,allow_single_code=True)
            literal_length+=len(value)
            encoded=''.join('#'+str(ord(c)) for c in value) or "''"
            edits.append((part[0].start,part[0].end,f'__APCConcatLiteral({encoded},{len(value)})'))
            edits.extend((t.start,t.end,'') for t in part[1:])
            allowed.update(t.start for t in part if t.kind=='literal' or t.text=='#')
    if literal_length>255 or (destination_capacity is not None and literal_length>destination_capacity):
        raise ValueError('Constant portion of concatenation exceeds destination or 255-byte limit')
    return edits,allowed,used
