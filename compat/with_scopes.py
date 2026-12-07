"""Fail closed for a measured mikroPascal/FPC WITH evaluation difference."""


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
