"""Bounded constant-only legacy string expressions; no Char type conversion."""


def constant_string(tokens, *, allow_single_code=False):
    values=[]
    part_count=0
    i=0
    while i<len(tokens):
        token=tokens[i]
        if token.kind=='literal':
            value=token.text[1:-1]
            if "'" in value or any(not 1<=ord(c)<=127 for c in value):
                raise ValueError('Only ASCII literals without zero or embedded apostrophes are supported')
            i+=1
        elif token.text=='#' and i+1<len(tokens):
            number=tokens[i+1]
            if number.kind!='number' or not number.text.isascii() or not number.text.isdecimal():
                raise ValueError('Character codes in constant strings require decimal ASCII 1..127')
            if len(number.text)>3 or not 1<=int(number.text)<=127:
                raise ValueError('Character codes in constant strings require decimal ASCII 1..127')
            value=chr(int(number.text));i+=2
        else:
            raise ValueError('Only literal and decimal ASCII code concatenation is supported; variables require a separate lowering')
        part_count+=1
        values.append(value)
        if part_count>32 or sum(map(len,values))>255:
            raise ValueError('Constant string expression exceeds 32 parts or 255 bytes')
        if i==len(tokens):break
        if tokens[i].text!='+' or i+1==len(tokens):
            raise ValueError('Constant string parts require a plus separator')
        i+=1
    if not part_count or (part_count==1 and tokens[0].kind!='literal' and not allow_single_code):
        raise ValueError('A single character code is not a legacy whole-string assignment')
    return ''.join(values)
