"""Lower writable byte selectors on scalar storage and verified Word fields."""

INDEX = {'lo': 0, 'hi': 1, 'higher': 2, 'highest': 3}


def lower_byte_destinations(tokens, path):
    from .frontend import CompatibilityError

    keys = [token.text.lower() for token in tokens]
    assignments, word_fields = [], {}
    for i, key in enumerate(keys):
        if key not in INDEX or keys[i+1:i+2] != ['(']:
            continue
        depth, close = 1, i+2
        while close < len(keys) and depth:
            if keys[close] == '(':
                depth += 1
            elif keys[close] == ')':
                depth -= 1
            if depth:
                close += 1
        if keys[close+1:close+2] != [':=']:
            continue
        assignments.append((i,close))
        if (key in ('lo', 'hi') and close == i+5 and keys[i+3] == '.'
                and tokens[i+2].kind == tokens[i+4].kind == 'id'):
            word_fields[i] = tokens[i+4].start

    verified_fields = set()
    if word_fields:
        from .record_members import allowed_members
        verified_fields = allowed_members(tokens, path, ordinary_word_fields=word_fields.values())
    edits, destinations = [], set()
    for i,close in assignments:
        direct = close == i+3 and tokens[i+2].kind == 'id'
        if ((not direct and word_fields.get(i) not in verified_fields) or
                (i and keys[i-1] in ('.', '@', '^'))):
            raise CompatibilityError(path, tokens[i], 'MP040',
                                     'Writable byte selectors require a named integer variable or Lo/Hi of an ordinary Word field')
        edits.append((tokens[i].start, tokens[i].end, 'MikroByteSlot'))
        edits.append((tokens[close].start, tokens[close].end, f', {INDEX[keys[i]]})^'))
        destinations.add(tokens[i].start)
    return edits, destinations
