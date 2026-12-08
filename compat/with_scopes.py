"""Fail closed for a measured mikroPascal/FPC WITH evaluation difference."""


def structured_with_end(tokens, keys, index):
    """Find the lexical end of a WITH Name DO BEGIN ... END statement."""
    if keys[index+2:index+4]!=['do','begin'] or tokens[index+1].kind!='id':
        return None
    depth = 1
    for i in range(index+4,len(keys)):
        key = keys[i]
        if key in ('begin','case','try'):
            depth += 1
        elif key=='end':
            depth -= 1
            if depth==0:
                return i if keys[i+1:i+2] in ([';'],['else'],['end'],['until'],['.']) else None
        elif key in ('asm','record','procedure','function','operator','implementation','initialization','finalization'):
            return None
    return None


def guard_pointer_with(tokens, path):
    from .frontend import CompatibilityError
    keys = [t.text.lower() for t in tokens]
    for i, key in enumerate(keys):
        if key != 'with':
            continue
        # A caret anywhere in the target is conservative: pointer reads inside
        # an array index also need an independently verified evaluation policy.
        for j in range(i+1, len(keys)):
            if keys[j] in ('do', ';', 'begin', 'end'):
                break
            if keys[j] == '^':
                raise CompatibilityError(path, tokens[j], 'MP021',
                    'Pointer WITH evaluation differs: mikroPascal follows pointer rebinding, FPC captures the initial record; use explicit field accesses')
