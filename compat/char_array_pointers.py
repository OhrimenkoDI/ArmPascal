"""Name anonymous pointers to statically sized Pascal Char arrays."""

from .callback_project import Module
from .chararrays import char_arrays
from .ram_scopes import ScalarScopes


def lower_char_array_pointers(tokens, path):
    keys = [token.text.casefold() for token in tokens]
    candidates = [i for i in range(2, len(keys)) if keys[i-2:i+1] == [':', '^', 'array']]
    if not candidates:
        return [], set()
    arrays = char_arrays(tokens)
    declarations = [i for i in candidates if i in arrays]
    if not declarations:
        return [], set()

    from .frontend import CompatibilityError

    def fail(index, reason):
        raise CompatibilityError(path, tokens[index], 'MP018', reason)

    module = Module(tokens, path)
    scopes = ScalarScopes(module, {}, fail)
    sections = {}
    edits, covered = [], set()
    for i in declarations:
        identifier = i - 3
        _, end, _ = arrays[i]
        section = next((j for j in range(identifier-1, 0, -1) if keys[j] in
                        ('var', 'const', 'type', 'record', 'begin', 'end', 'procedure', 'function',
                         'program', 'unit', 'interface', 'implementation')), 0)
        if (identifier < 2 or tokens[identifier].kind != 'id' or keys[identifier-1] == ','
                or keys[section] != 'var' or scopes.owners[identifier] != 0
                or identifier not in module.declarations or keys[end+1:end+2] != [';']):
            fail(i, 'Anonymous Char array pointers require one module-level VAR declaration')
        bound = tokens[i+2:end-2]
        if (keys[i+1] != '[' or keys[end-2] != ']' or not bound
                or any(token.kind not in ('id', 'number', 'hex') and token.text not in ('+', '-', '(', ')', '..')
                       for token in bound)):
            fail(i, 'Anonymous Char array pointers require one fixed array dimension')
        alias = f'APCCharArrayTarget{identifier}'
        if alias.casefold() in keys:
            fail(i, 'The generated Char array type name conflicts with a source identifier')
        bounds = ' '.join('$' + token.text[2:] if token.text[:2].lower() == '0x' else token.text
                          for token in bound)
        if '..' not in keys[i+2:end-2]:
            bounds = f'0..({bounds})'
        sections.setdefault(section, []).append(f'  {alias} = array[{bounds}] of System.AnsiChar;')
        edits.append((tokens[i].start, tokens[end].end, alias))
        covered.add(tokens[i].start)
    for section, aliases in sections.items():
        edits.append((tokens[section].start, tokens[section].start, 'type\n' + '\n'.join(aliases) + '\n'))
    return edits, covered
