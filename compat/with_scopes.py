"""Bounded checks for Pascal WITH statements and named LABEL lists."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ApprovedWith:
    start: int
    end: int
    field_positions: frozenset[int]


def named_label_positions(tokens,keys,index):
    end=next((i for i in range(index+1,len(keys)) if keys[i]==';'),len(keys))
    names=range(index+1,end,2)
    if (end==len(keys) or (end-index)%2 or not names
            or any(tokens[i].kind!='id' for i in names)
            or any(keys[i]!=',' for i in range(index+2,end,2))):
        return None
    return names


def declared_named_labels(tokens, keys):
    labels = set()
    for i, key in enumerate(keys):
        if key=='label':
            positions=named_label_positions(tokens,keys,i)
            if positions is None:
                return None
            labels.update(keys[position] for position in positions)
    for i, key in enumerate(keys):
        if key=='goto' and (i+1>=len(keys) or keys[i+1] not in labels):
            return None
    return labels


def approved_with_at(approved, index):
    if approved is None:
        return None
    if isinstance(approved, ApprovedWith):
        return approved if approved.start == index else None
    return approved.get(index)


def structured_with_end(tokens, keys, index, approved=None):
    """Find the lexical end of a direct or separately verified WITH statement."""
    scope = approved_with_at(approved,index)
    if scope is not None:
        return scope.end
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
