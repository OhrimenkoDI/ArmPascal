"""Conservative storage lowering for simple legacy string variables/var parameters.

This is not a general Pascal type checker. Ambiguous names, string type aliases,
record fields, value parameters and unrecognised whole-string operations fail closed.
"""
from dataclasses import dataclass


@dataclass
class StringVariable:
    capacity: int | None
    parameter: bool


def declaration_names(tokens, colon):
    """Return identifier indices immediately before a declaration's colon."""
    result = []
    i = colon-1
    while i >= 0 and tokens[i].kind == 'id':
        result.append(i)
        if i < 2 or tokens[i-1].text != ',': break
        i -= 2
    return list(reversed(result))


def project_symbols(sources, paths=None):
    from .frontend import tokenize
    routines, strings = set(), set()
    for index, source in enumerate(sources):
        path = str(paths[index]) if paths is not None else '<source>'
        tokens = [t for t in tokenize(source, path) if t.kind not in ('space', 'comment')]
        for i, t in enumerate(tokens):
            if t.text.lower() in ('procedure', 'function') and i+1 < len(tokens):
                routines.add(tokens[i+1].text.lower())
            if t.text.lower() == 'string' and i and tokens[i-1].text == ':':
                strings.update(tokens[n].text.lower() for n in declaration_names(tokens, i-1))
    return routines, strings


def lower_strings(tokens, path, routines=(), external_strings=()):
    from .frontend import CompatibilityError
    edits, handled_literals = [], set()
    def fail(i, message):
        raise CompatibilityError(path, tokens[i], 'MP016', message)
    keys = [t.text.lower() for t in tokens]
    string_positions = [i for i, key in enumerate(keys) if key == 'string' and tokens[i].kind == 'id']
    length_positions = [i for i, t in enumerate(tokens) if t.kind == 'id' and keys[i] == 'length']
    if not string_positions and not external_strings and not length_positions:
        return edits, handled_literals
    if string_positions and any(k in ('object', 'class') for k in keys):
        fail(string_positions[0], 'Strings in modules containing objects/classes need a full scope/type checker')
    # Plain records do not change unrelated string storage. Identify their
    # complete bodies, including nested records, before considering variables.
    # Fields remain outside the flat string symbol table until typed field access
    # is implemented; never let a field inherit a preceding VAR section.
    record_stack = []
    for i, key in enumerate(keys):
        if tokens[i].kind != 'id': continue
        if key == 'record': record_stack.append(i)
        if record_stack:
            if key == 'string':
                fail(i, 'String record fields need typed field access and are not supported yet')
            if key in ('procedure', 'function', 'begin'):
                fail(i, 'Record methods are not supported with legacy strings')
            if key == 'end': record_stack.pop()
    if record_stack: fail(record_stack[-1], 'Unclosed record declaration')

    # Identify routine parameter groups independently of declarations and bodies.
    regions = []
    for i, key in enumerate(keys):
        if key not in ('procedure', 'function') or i+2 >= len(tokens) or keys[i+2] != '(':
            continue
        depth, group_start = 1, i+3
        for j in range(i+3, len(tokens)):
            if keys[j] == '(': depth += 1
            if keys[j] == ')': depth -= 1
            if depth == 0 or (depth == 1 and keys[j] == ';'):
                regions.append((group_start, j, keys[group_start] == 'var'))
                group_start = j+1
            if depth == 0: break

    variables, declarations, declared_other = {}, set(), set()
    for i, key in enumerate(keys):
        if key != ':': continue
        names = declaration_names(tokens, i)
        if not names or i+1 >= len(tokens): continue
        if keys[i+1] != 'string':
            declared_other.update(keys[n] for n in names)
            continue
        j = i+1
        region = next((r for r in regions if r[0] <= i < r[1]), None)
        if region:
            if not region[2] or keys[j+1] == '[':
                fail(j, 'Only unsized var string parameters are supported')
            capacity = None
            end = j
            replacement = 'array of System.Byte'
        else:
            previous_section = next((keys[k] for k in range(names[0]-1, -1, -1)
                                     if keys[k] in ('var', 'const', 'type', 'begin', 'implementation', 'end')), None)
            if previous_section != 'var': fail(j, 'Only direct string variable declarations are supported')
            if j+3 >= len(tokens) or keys[j+1] != '[' or tokens[j+2].kind != 'number' or keys[j+3] != ']':
                fail(j, 'String storage requires a decimal constant capacity: string[N]')
            capacity = int(keys[j+2])
            if not 1 <= capacity <= 65534: fail(j, 'Supported string capacity is 1..65534')
            end = j+3
            replacement = f'array[0..{capacity}] of System.Byte'
        if end+1 >= len(tokens) or keys[end+1] not in (';', ')'):
            fail(j, 'String initializers and compound type declarations are not supported')
        for n in names:
            var = StringVariable(capacity, region is not None)
            if keys[n] in variables and variables[keys[n]] != var:
                fail(n, 'Shadowed string names with different types are not supported')
            variables[keys[n]] = var
            declarations.add(n)
        declarations.update(range(j, end+1))
        edits.append((tokens[j].start, tokens[end].end, replacement))
    for i in string_positions:
        if i not in declarations: fail(i, 'String aliases, return types and compound string types are not supported')
    for name in variables.keys() & declared_other:
        fail(next(i for i, k in enumerate(keys) if k == name), 'A string name also declares a non-string value in this module')

    local_routines = {keys[i+1] for i, key in enumerate(keys[:-1]) if key in ('procedure', 'function')}
    callable_names = set(routines) | local_routines | {'longwordtohex', 'sizeof', 'length'}
    for i in length_positions:
        if ('length' in set(routines) | local_routines or i == 0 or
                keys[i-1] in ('.', '@') or i+3 >= len(keys) or
                keys[i+1] != '(' or keys[i+3] != ')' or
                keys[i+2] not in variables):
            fail(i, 'Length requires one directly declared string variable; overrides and qualified calls are unsupported')
        # Until we have typed expression lowering, fail closed for arithmetic in
        # the same semicolon-delimited statement, including enclosing parentheses.
        # Native Length(s)-1 is unsigned 32-bit; FPC can promote it to signed 64-bit.
        # Do not silently substitute FPC rules, even if a particular input is safe.
        start = next((j+1 for j in range(i-1, -1, -1) if keys[j] == ';'), 0)
        end = next((j for j in range(i+4, len(keys)) if keys[j] == ';'), len(keys))
        if any(tokens[j].kind != 'literal' and keys[j] in
               ('+', '-', '*', '/', 'div', 'mod', 'shl', 'shr') for j in range(start, end)):
            fail(i, 'Length arithmetic needs legacy integer-promotion rules; arithmetic in this statement is not supported yet')
        edits.append((tokens[i].start, tokens[i].end, 'MikroStringLength'))
    # These have FPC array meanings or unimplemented legacy library semantics.
    forbidden_calls = {'high', 'low', 'setlength', 'concat', 'copy', 'delete',
                       'insert', 'pos', 'str', 'write', 'writeln', 'read', 'readln', 'pchar'}
    imported_names = set(external_strings)-variables.keys()-declared_other
    used = set()
    for i, key in enumerate(keys):
        if i in declarations or tokens[i].kind != 'id': continue
        if key in imported_names:
            fail(i, 'Imported string variables must be accessed through a supported var string routine')
        if key not in variables or i in used: continue
        before = keys[i-1] if i else ''
        after = keys[i+1] if i+1 < len(keys) else ''
        if before == '.': fail(i, 'Qualified string access is not supported')
        if after == '[': continue  # Array indexing already has the required zero origin.
        if before == '@':
            if variables[key].parameter: fail(i, 'Address of an open string parameter is not supported')
            continue
        if after == ':=':
            if i+3 >= len(tokens) or keys[i+3] not in (';', 'end', 'else'):
                fail(i, 'Only direct literal or string-variable assignment is supported; no concatenation')
            rhs = tokens[i+2]
            if rhs.kind == 'literal':
                if variables[key].parameter:
                    fail(i+2, 'Literal assignment to an unsized string parameter is not supported by the reference compiler')
                value = rhs.text[1:-1]
                if "'" in value or any(ord(c) > 127 for c in value) or len(value) > 255:
                    fail(i+2, 'Only ASCII literals up to 255 bytes without embedded apostrophes are supported')
                if variables[key].capacity is not None and len(value) > variables[key].capacity:
                    fail(i+2, 'String literal exceeds destination capacity')
                helper = 'MikroStringAssignLiteral'
                handled_literals.add(i+2)
            elif rhs.kind == 'id' and keys[i+2] in variables:
                dest, source = variables[key], variables[keys[i+2]]
                if dest.capacity is not None and source.capacity is not None and source.capacity > dest.capacity:
                    fail(i+2, 'Source string capacity exceeds destination capacity')
                helper = 'MikroStringCopy'
                used.add(i+2)
            else: fail(i+2, 'String assignment requires a declared string variable or ASCII literal')
            edits.extend([(tokens[i].start, tokens[i].start, helper+'('),
                          (tokens[i+1].start, tokens[i+1].end, ','),
                          (rhs.end, rhs.end, ')')])
            continue
        # A whole string may be passed only as a direct, simple routine argument.
        if before not in ('(', ',') or after not in (',', ')'):
            fail(i, 'Unsupported whole-string operation')
        depth, opening = 0, None
        for j in range(i-1, -1, -1):
            if keys[j] == ')': depth += 1
            elif keys[j] == '(':
                if depth == 0:
                    opening = j
                    break
                depth -= 1
        callee = keys[opening-1] if opening and tokens[opening-1].kind == 'id' else ''
        if callee not in callable_names or callee in forbidden_calls:
            fail(i, 'String argument requires a declared routine or a supported compatibility function')
        if callee == 'sizeof' and variables[key].parameter:
            fail(i, 'SizeOf an unsized string parameter has not been validated')
        if callee == 'longwordtohex' and variables[key].capacity is not None and variables[key].capacity < 8:
            fail(i, 'LongWordToHex requires room for 8 digits and a zero terminator')
    return edits, handled_literals
