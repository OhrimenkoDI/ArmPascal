"""Lower bounded, side-effect-free variable string concatenation."""
from .chararrays import index_in_bounds
from .literals import constant_string


def append_fixed_source(tokens, parts, index, variables, destination, assignment, resolve_name):
    if any(not part for part in parts):
        raise ValueError('Empty long concatenation operand')
    source, = parts[index]
    storage = variables[source.text.lower()]
    if storage.capacity is None or not 1<=storage.capacity<=255:
        raise ValueError('Long self-append source requires fixed capacity 1..255')
    prefix = ''.join(constant_string(part, allow_single_code=True, resolve_name=resolve_name)
                     for part in parts[1:index])
    suffix = ''.join(constant_string(part, allow_single_code=True, resolve_name=resolve_name)
                     for part in parts[index+1:])
    if len(prefix)>255 or len(suffix)>255 or len(prefix)+len(suffix)>variables[destination.text.lower()].capacity:
        raise ValueError('Literal fragments exceed long-append capacity')

    head = tokens[0]
    edits = [(destination.start, destination.start, 'MikroStrings.__APCAppendParts('),
             (assignment.start, assignment.end, ','),
             (head.start, head.end, encode_literal(prefix)+','),
             (source.end, source.end, ','+encode_literal(suffix)+')')]
    edits.extend((token.start,token.end,'') for token in tokens[1:] if token is not source)
    allowed = {token.start for token in tokens if token.kind=='literal' or token.text=='#'}
    return edits, allowed, {head.start, source.start}


def append_long_literal(tokens, destination, assignment, resolve_name):
    suffix = tokens[2:]
    value = constant_string(suffix, allow_single_code=True, resolve_name=resolve_name)
    edits = [(destination.start, destination.start, 'MikroStrings.__APCAppendLiteral('),
             (assignment.start, assignment.end, ','), (tokens[0].start, tokens[0].end, ''),
             (tokens[1].start, tokens[1].end, ''),
             (suffix[0].start, suffix[0].end, encode_literal(value)),
             (tokens[-1].end, tokens[-1].end, ')')]
    edits.extend((token.start,token.end,'') for token in suffix[1:])
    allowed = {token.start for token in suffix if token.kind == 'literal' or token.text == '#'}
    return edits, allowed, {tokens[0].start}

def concat_parts(tokens, variables, destination, assignment, resolve_name=None):
    parts = []
    first = 0
    separators = []
    for i, token in enumerate(tokens):
        if token.text == '+':
            parts.append(tokens[first:i])
            separators.append(token)
            first = i + 1
    parts.append(tokens[first:])
    if not 2 <= len(parts) <= 16:
        raise ValueError('Variable concatenation requires 2..16 simple parts')

    name = destination.text.lower()
    capacity = variables[name].capacity
    long_prefix = None
    if capacity is not None and capacity > 255 and len(parts[0]) == 1 and parts[0][0].text.lower() == name:
        sources = [i for i, part in enumerate(parts[1:], 1) if len(part)==1
                   and part[0].kind=='id' and part[0].text.lower() in variables]
        if len(sources)==1:
            return append_fixed_source(tokens,parts,sources[0],variables,destination,assignment,resolve_name)
        if sources:
            long_prefix = tokens[0], separators[0]
            parts, separators = parts[1:], separators[1:]
        else:
            return append_long_literal(tokens,destination,assignment,resolve_name)

    allowed, used, elements = set(), set(), set()
    values = []
    open_prefix = False
    for index, part in enumerate(parts):
        if not part:
            raise ValueError('Empty concatenation operand')
        token = part[0]
        if len(part) == 1 and token.kind == 'id' and token.text.lower() in variables:
            variable = variables[token.text.lower()]
            if variable.capacity is None:
                open_prefix = (index==0 and not long_prefix and variable.parameter
                               and capacity is not None and 1<=capacity<=255)
                if not open_prefix:
                    raise ValueError('Open string concatenation requires a fixed destination and a leading var string')
            elif not 1<=variable.capacity<=255:
                raise ValueError('Concatenation inputs require fixed string capacity 1..255')
            values.append(None)
            used.add(token.start)
        elif (len(part)==4 and token.kind=='id' and token.text.lower() in variables
              and part[1].text=='[' and part[3].text==']'):
            variable = variables[token.text.lower()]
            if (variable.character_array or variable.capacity is None
                    or part[2].kind not in ('number','hex') or not index_in_bounds(part[2],variable)):
                raise ValueError('Concatenated string elements require a fixed string and an in-bounds constant index')
            values.append(None)
            elements.add(token.start)
            used.add(token.start)
        else:
            values.append(constant_string(part, allow_single_code=True, resolve_name=resolve_name))
            allowed.update(t.start for t in part if t.kind == 'literal' or t.text == '#')

    if open_prefix and any(value is None for value in values[1:]):
        raise ValueError('Open string concatenation requires literal suffix fragments')
    if long_prefix and elements:
        raise ValueError('Long append requires fixed strings and literal fragments')
    if elements and (parts[0][0].start in elements or (values[0] is not None and len(values[0])==1)):
        raise ValueError('Concatenated string elements require a String operand before the first element')
    literal_length = sum(len(value) for value in values if value is not None)
    if literal_length > 255 or (capacity is not None and literal_length > capacity):
        raise ValueError('Constant portion of concatenation exceeds destination or 255-byte limit')

    if (not long_prefix and not elements and len(parts) >= 3 and parts[0][0].text.lower() == name
            and values[:2] == [None, None] and None not in values[2:]):
        # Pass the fixed buffers directly and merge adjacent literal suffixes.
        # Keep intervening whitespace/comments and their original locations.
        suffix = parts[2][0]
        encoded = encode_literal(''.join(values[2:]))
        edits = [(destination.start, destination.start, '__APCConcatAppend('),
                 (assignment.start, assignment.end, ','),
                 (tokens[0].start, tokens[0].end, ''),
                 (separators[0].start, separators[0].end, ''),
                 (separators[1].start, separators[1].end, ','),
                 (suffix.start, suffix.end, encoded),
                 (tokens[-1].end, tokens[-1].end, ')')]
        edits.extend((t.start, t.end, '') for t in tokens[tokens.index(suffix)+1:])
        return edits, allowed, used

    helper = '__APCConcatIndexed' if elements else '__APCConcat'
    edits = []
    if long_prefix:
        helper = 'MikroStrings.__APCAppendConcat'
        head, separator = long_prefix
        edits.extend(((head.start,head.end,''), (separator.start,separator.end,'')))
        used.add(head.start)
    edits.extend(((destination.start, destination.start, helper+'('),
                  (assignment.start, assignment.end, ',[')))
    edits.extend((t.start, t.end, ',') for t in separators)
    for part, value in zip(parts, values):
        token = part[0]
        if token.start in elements:
            edits.extend([(token.start, token.start, '__APCConcatElement('),
                          (part[-1].end, part[-1].end, ')')])
        elif value is None:
            edits.extend([(token.start, token.start, '__APCConcatSource('),
                          (token.end, token.end, ')')])
        else:
            edits.append((token.start, token.end, f'__APCConcatLiteral({encode_literal(value)},{len(value)})'))
            edits.extend((t.start, t.end, '') for t in part[1:])
    edits.append((tokens[-1].end, tokens[-1].end, '])'))
    return edits, allowed, used


def encode_literal(value):
    return ''.join('#'+str(ord(c)) for c in value) or "''"
