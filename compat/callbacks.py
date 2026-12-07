"""Bounded source-only native callback types in a single program module.

Native ^TFunction is a code pointer, not FPC's pointer to a procedural variable.
All code must be rebuilt; this deliberately provides no native binary ABI bridge.
"""


def lower_callbacks(tokens, path):
    from .frontend import CompatibilityError
    from .strings import declaration_names
    from .records import parameter_regions
    keys = [t.text.lower() for t in tokens]
    headers = []
    for i, key in enumerate(keys[:-1]):
        if key in ('function', 'procedure') and keys[i+1] == '(':
            depth = 1
            close = i+2
            while close < len(keys) and depth:
                if keys[close] == '(': depth += 1
                if keys[close] == ')': depth -= 1
                if depth: close += 1
            end = next((j for j in range(close+1, len(keys)) if keys[j] == ';'), len(keys))
            headers.append((i, close, end))
    if not headers:
        return [], set()
    named = {keys[i-2] for i, _, _ in headers if i >= 2 and keys[i-1] == '='}
    native_form = any('^' in keys[i:end] for i, _, end in headers) or any(
        keys[i] == '^' and keys[i+1] in named for i in range(len(keys)-1))
    if not native_form:
        # Existing ordinary Object Pascal procedural types keep their own syntax.
        return [], set()

    def fail(i, message):
        raise CompatibilityError(path, tokens[i], 'MP018', message)

    if not keys or keys[0] != 'program':
        fail(headers[0][0], 'Source callbacks currently require one program module; exported/imported callback types are not verified')
    for i, key in enumerate(keys):
        if key in ('external', 'asm', 'with', 'class', 'object', 'cdecl', 'stdcall',
                   'safecall', 'register', 'pascal', 'interrupt'):
            fail(i, 'Source callbacks cannot be combined with external ABI, assembly, calling conventions or object/WITH scopes')
    first_body = next((i for i, key in enumerate(keys[:-1]) if key == 'begin' or
                       (key in ('function', 'procedure') and tokens[i+1].kind == 'id')), len(keys))
    definitions = {}
    verified = set()
    for i, close, end in headers:
        if i >= first_body or i < 2 or keys[i-1] != '=' or tokens[i-2].kind != 'id':
            fail(i, 'Callback types must be named global declarations before routine bodies')
        if keys[i] != 'function' or keys[close+1:end] != [':', 'byte']:
            fail(i, 'Only the three verified Byte-returning USB callback signatures are supported')
        parameters = []
        first = i+2
        for stop in range(first, close+1):
            if stop == close or keys[stop] == ';':
                part = keys[first:stop]
                if len(part) < 3 or tokens[first].kind != 'id' or part[1] != ':':
                    fail(first, 'Callback parameters require individual names and verified value types')
                parameters.append(tuple(part[2:]))
                first = stop+1
        if parameters not in [[('^', 'byte')], [('^', 'byte'), ('byte',)],
                              [('^', 'byte'), ('^', 'byte')]]:
            fail(i, 'Unverified callback signature; expected (^Byte), (^Byte,Byte), or (^Byte,^Byte) returning Byte')
        name = keys[i-2]
        if name in definitions:
            fail(i-2, 'Callback type name has multiple declarations')
        definitions[name] = i-2
        verified.add(i)

    regions = parameter_regions(tokens)
    edits = []
    declarations = set()
    variables = set()
    for i, key in enumerate(keys):
        if key not in definitions or i == definitions[key]:
            continue
        # In this first scope, only variables and record fields use ^TCallback.
        # Pointer aliases, arrays, parameters and function results need metadata
        # beyond a local declaration and remain explicit errors.
        if i < 2 or keys[i-2:i] != [':', '^']:
            fail(i, 'Callback type use requires a direct variable or record field declared as ^TCallback')
        names = declaration_names(tokens, i-2)
        if not names or any(a <= i < b for a, b, var in regions):
            fail(i, 'Callback parameters are not yet verified')
        if names[0] > 0 and keys[names[0]-1] in ('function', 'procedure'):
            fail(i, 'Callback return values are not yet verified')
        if i+1 >= len(keys) or keys[i+1] != ';':
            fail(i, 'Callback declarations require an ordinary field/variable terminator')
        for index in names:
            if keys[index] in variables:
                fail(index, 'Callback variable/field names must be unambiguous in this module')
            variables.add(keys[index])
            declarations.add(index)
        edits.append((tokens[i-1].start, tokens[i-1].end, ''))
    for colon, key in enumerate(keys):
        if key != ':':
            continue
        for index in declaration_names(tokens, colon):
            if keys[index] in variables and index not in declarations:
                fail(index, 'Callback name is shadowed by another declaration')
    for i, key in enumerate(keys[:-1]):
        if key in ('function', 'procedure', 'operator') and keys[i+1] in variables:
            fail(i+1, 'Callback name is also a routine name')
        if (key in variables and keys[i+1] == '=' and i > 0 and
                keys[i-1] in ('const', 'type', ';')):
            fail(i, 'Callback name is shadowed by a constant or type')
    for i, key in enumerate(keys[:-1]):
        if key == '^' and i > 0 and keys[i-1] in variables:
            if keys[i+1] != '(':
                fail(i, 'Callback dereference is verified only for a direct invocation')
            edits.append((tokens[i].start, tokens[i].end, ''))
    return edits, verified
