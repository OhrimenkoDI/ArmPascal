"""Literal byte values in explicit casts and proven string-element contexts.

No scalar Char substitution, literal arithmetic, implicit encoding or apostrophe
decoding. Keep each removed token's source span separate to preserve comments.
"""


def ordinal(tokens, start):
    t=tokens[start]
    if t.kind=='literal' and len(t.text)==3 and 1<=ord(t.text[1])<=127:
        return ord(t.text[1]),start+1
    if t.text=='#' and start+1<len(tokens):
        n=tokens[start+1]
        if (n.kind=='number' and n.text.isascii() and len(n.text)<=3 and n.text==str(int(n.text)) and
                t.end==n.start and 0<=int(n.text)<=255):
            return int(n.text),start+2
    return None


def replacement(tokens,start,value,end):
    return ([(tokens[start].start,tokens[start].end,f'System.Byte({value})')]+
            [(t.start,t.end,'') for t in tokens[start+1:end]])


def byte_cast_literals(tokens):
    edits,handled=[],set()
    keys=[t.text.lower() for t in tokens]
    for i,t in enumerate(tokens):
        if i<2 or keys[i-2:i]!=['byte','('] or (i>=3 and keys[i-3]=='.'):continue
        parsed=ordinal(tokens,i)
        if parsed is None:continue
        value,end=parsed
        if end<len(tokens) and keys[end]==')':
            edits.extend(replacement(tokens,i,value,end));handled.add(t.start)
    return edits,handled


def string_index_literals(tokens,variables):
    edits,handled=[],set()
    keys=[t.text.lower() for t in tokens]
    relations={'=','<>','<','>','<=','>='}
    starts={'(',':=','if','while','until','and','or'}
    ends={')','then','do','and','or',';','end','else'}
    for i,t in enumerate(tokens):
        if (keys[i] not in variables or variables[keys[i]].character_array or
                i+4>=len(tokens) or keys[i+1]!='[' or keys[i+3]!=']' or
                tokens[i+2].kind not in ('id','number','hex')):continue
        op=keys[i+4]
        if op in relations|{':='} and i+5<len(tokens):
            parsed=ordinal(tokens,i+5)
            before=keys[i-1] if i else ''
            allowed_before={'begin',';','then','else','do'} if op==':=' else starts
            if parsed is not None and before in allowed_before:
                value,end=parsed
                allowed_end={';','end','else'} if op==':=' else ends
                if end<len(tokens) and keys[end] in allowed_end:
                    edits.extend(replacement(tokens,i+5,value,end));handled.add(tokens[i+5].start)
        # A literal can also be the left operand, e.g. '0' <= value[i].
        if i>=3 and keys[i-1] in relations and keys[i+4] in ends:
            for start in [i-2,i-3]:
                parsed=ordinal(tokens,start)
                if parsed is None:continue
                value,end=parsed
                if end==i-1 and start>0 and keys[start-1] in starts:
                    edits.extend(replacement(tokens,start,value,end));handled.add(tokens[start].start)
    return edits,handled
