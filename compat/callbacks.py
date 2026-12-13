"""Bounded source-only native callback types with explicit project visibility.

Native ^TFunction is a code pointer, not FPC's pointer to a procedural variable.
All code must be rebuilt; this deliberately provides no native binary ABI bridge.
"""


def _shadowed_locals(tokens, path, verified, declarations, collisions, project, imported, fail):
    """Classify plain locals only where a callback name is reused."""
    from .callback_project import Module
    from .ram_scopes import ScalarScopes

    module = Module(tokens, path)
    keys = module.keys

    def unsupported(i, _reason):
        fail(i, 'Callback shadowing requires simple top-level routine scopes')

    scopes = ScalarScopes(module, {}, unsupported, callback_headers=verified)
    plain = set()
    for index, colon in collisions:
        name = keys[index]
        owner = scopes.owners[index]
        local = [b for b in scopes.names.get(name, ()) if b.scope == owner]
        if (not owner or index in scopes.fields or len(local) != 1
                or local[0].declaration != index or local[0].storage not in ('local', 'value-parameter')):
            fail(index, 'Callback name is shadowed by an ambiguous or unsupported declaration')
        if name in imported:
            # The export table includes record fields as well as variables.
            unit, position, _ = next(c for c in imported[name] if c[2] <= index)
            source = next(m for m in project.modules if m.is_unit and m.name == unit)
            section = next((k for k in reversed(source.keys[:position])
                            if k in ('var', 'record', 'end', 'const', 'type')), None)
            outer = section == 'var'
        else:
            outer = any(b.scope == 0 and b.storage == 'module' and b.declaration in declarations
                        and b.declaration < index for b in scopes.names.get(name, ()))
        if not outer:
            fail(index, 'Callback shadowing requires a direct module variable')
        if index in declarations:
            continue  # Both declarations are callbacks. Both use direct FPC invocation.
        end = colon+1
        if keys[end:end+1] == ['^']:
            end += 1
        if keys[end:end+1] != ['byte'] or keys[end+1:end+2] not in ([';'], [')']):
            fail(index, 'Only Byte and ^Byte locals may hide a callback name')
        plain.add((owner, name))
    return {i for i, key in enumerate(keys) if (scopes.owners[i], key) in plain
            and (not i or keys[i-1] != '.')}


def lower_callbacks(tokens, path, project=None):
    from .frontend import CompatibilityError
    from .strings import declaration_names
    from .records import parameter_regions
    keys = [t.text.lower() for t in tokens]
    from .callback_project import headers as find_headers
    headers = find_headers(tokens)
    imported_types, imported_vars, imported_decls, all_types, modules = {}, {}, {}, set(), set()
    if project is not None and project.all_types:
        imported_types, imported_vars, imported_decls, all_types, modules = project.context(tokens, path)
    named = {keys[i-2] for i, _, _ in headers if i >= 2 and keys[i-1] == '='}
    native_form = any('^' in keys[i:end] for i, _, end in headers) or any(
        keys[i] == '^' and keys[i+1] in named for i in range(len(keys)-1))
    imported_use = any(k in imported_types or k in imported_vars for k in keys)
    hidden_use = any(keys[i] == '^' and keys[i+1] in all_types for i in range(len(keys)-1))
    if not native_form and not imported_use and not hidden_use:
        # Existing ordinary Object Pascal procedural types keep their own syntax.
        return [], set()

    def fail(i, message):
        raise CompatibilityError(path, tokens[i], 'MP018', message)

    if not keys or keys[0] not in ('program', 'unit') or (keys[0] == 'unit' and project is None):
        fail(headers[0][0] if headers else 0, 'Callback units require the complete source project and explicit USES metadata')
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
            fail(i, 'Only verified Byte-returning callback signatures are supported')
        # Expand groups for signature validation only. The generated source
        # keeps the original parameter names, comments and column mapping.
        parameters = []
        seen = set()
        first = i+2
        for stop in range(first, close+1):
            if stop != close and keys[stop] != ';':
                continue
            index = first
            count = 0
            while True:
                if (index >= stop or tokens[index].kind != 'id'
                        or keys[index] in ('var', 'const', 'out', 'constref')):
                    fail(index, 'Callback parameters require named value arguments')
                if keys[index] in seen:
                    fail(index, 'Repeated callback parameter name')
                seen.add(keys[index])
                count += 1
                index += 1
                if index >= stop or keys[index] != ',':
                    break
                index += 1
            if index+1 >= stop or keys[index] != ':':
                fail(index, 'Callback parameter group requires a type')
            kind = tuple(keys[index+1:stop])
            parameters.extend([kind] * count)
            first = stop+1
        if parameters == [('^', 'byte'), ('word',)]:
            # The by-value argument must still denote the 16-bit system type.
            from .callback_project import Module
            from .scoped_aliases import declared_names
            if (any(keys[n] == 'word' for n in declared_names(Module(tokens, path)))
                    or any(c[2] <= i for c in imported_decls.get('word', ()))):
                fail(i, 'A declaration shadows the verified Word callback argument type')
        elif parameters not in [[('^', 'byte')], [('^', 'byte'), ('byte',)],
                                [('^', 'byte'), ('^', 'byte')]]:
            fail(i, 'Unverified callback signature; expected (^Byte), (^Byte,Byte), '
                    '(^Byte,Word) or (^Byte,^Byte) returning Byte')
        name = keys[i-2]
        if name in definitions:
            fail(i-2, 'Callback type name has multiple declarations')
        definitions[name] = i-2
        verified.add(i)

    # Imports are not transitive, and implementation-only imports cannot leak
    # into the interface. Reject conflicts instead of guessing Pascal precedence.
    for i, key in enumerate(keys):
        if key == 'byte' and any(c[2] <= i for c in imported_decls.get('byte', [])):
            fail(i, 'Imported declaration shadows the verified Byte callback type')
        if key in imported_types or key in imported_vars:
            candidates = imported_types.get(key, []) + imported_vars.get(key, [])
            visible = [c for c in candidates if c[2] <= i]
            if len(visible) != 1:
                fail(i, 'Callback import is ambiguous or not visible in this section')
            if i >= 2 and keys[i-1] == '.' and keys[i-2] in modules:
                fail(i, 'Unit-qualified callback names are unsupported. Import the unit directly in USES and use the unqualified name.')
            competing = [c for c in imported_decls.get(key, []) if c[2] <= i]
            if len(competing) != 1:
                fail(i, 'Imported callback name conflicts with another exported declaration')
        if i and keys[i-1] == '^' and key in all_types and key not in definitions and key not in imported_types:
            fail(i, 'Callback type is private, missing from USES, or only transitively imported')
    for name in imported_types:
        if name in definitions:
            fail(definitions[name], 'Local callback type shadows an imported callback type')
    definitions.update({name: -1 for name in imported_types})
    regions = parameter_regions(tokens)
    edits = []
    declarations = set()
    variables = set(imported_vars)
    collisions = []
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
                collisions.append((index, i-2))
            elif any(c[2] <= index for c in imported_decls.get(keys[index], [])):
                fail(index, 'Local callback variable/field shadows an imported declaration')
            variables.add(keys[index])
            declarations.add(index)
        edits.append((tokens[i-1].start, tokens[i-1].end, ''))
    for colon, key in enumerate(keys):
        if key != ':':
            continue
        for index in declaration_names(tokens, colon):
            if keys[index] in variables and index not in declarations:
                collisions.append((index, colon))
    plain = (_shadowed_locals(tokens, path, verified, declarations, collisions, project, imported_vars, fail)
             if collisions else set())
    for i, key in enumerate(keys[:-1]):
        if key in definitions and definitions[key] == i and any(c[2] <= i for c in imported_decls.get(key, [])):
            fail(i, 'Local callback type shadows an imported declaration')
        if key in ('function', 'procedure', 'operator') and keys[i+1] in variables:
            fail(i+1, 'Callback name is also a routine name')
        if (key in variables and keys[i+1] == '=' and i > 0 and
                keys[i-1] in ('const', 'type', ';')):
            fail(i, 'Callback name is shadowed by a constant or type')
    for i, key in enumerate(keys[:-1]):
        if key == '^' and i > 0 and keys[i-1] in variables:
            if i-1 in plain:
                if keys[i+1] == '(':
                    fail(i, 'Local data pointer cannot invoke the hidden callback')
                continue
            if keys[i+1] != '(':
                fail(i, 'Callback dereference is verified only for a direct invocation')
            edits.append((tokens[i].start, tokens[i].end, ''))
    return edits, verified
