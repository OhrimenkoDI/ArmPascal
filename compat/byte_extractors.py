"""Lower writable byte selectors on direct scalar storage."""

INDEX = {'lo': 0, 'hi': 1, 'higher': 2, 'highest': 3}


def lower_byte_destinations(tokens, path):
    from .frontend import CompatibilityError

    keys = [token.text.lower() for token in tokens]
    edits, destinations = [], set()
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
        if close != i+3 or tokens[i+2].kind != 'id' or (i and keys[i-1] in ('.', '@', '^')):
            raise CompatibilityError(path, tokens[i], 'MP040', 'Writable byte selectors require a directly named integer variable')
        edits.append((tokens[i].start, tokens[i].end, 'MikroByteSlot'))
        edits.append((tokens[close].start, tokens[close].end, f', {INDEX[key]})^'))
        destinations.add(tokens[i].start)
    return edits, destinations
