"""Lower writable byte selectors on scalar storage and verified Word fields."""

INDEX = {'lo': 0, 'hi': 1, 'higher': 2, 'highest': 3}


DIRECT_WORD_TARGETS = {'STM32F401CC', 'STM32F401RC', 'STM32F401RE'}
WORD_TYPES = {'integer', 'word'}
STORAGE_DIRECTIVES = {'absolute', 'volatile', 'sfr', 'far', 'external'}


def direct_word_destinations(tokens, path, assignments, target, project):
    candidates = [start for start, close in assignments
                  if close == start + 3 and tokens[start].text.lower() in ('lo', 'hi')
                  and tokens[start + 2].kind == 'id']
    if target not in DIRECT_WORD_TARGETS or not candidates:
        return set()
    from .callback_project import Module
    from .ram_scopes import ScalarScopes
    from .scoped_aliases import declared_names
    from .sbit_bindings import public_names

    module = Module(tokens, path)
    names = {module.keys[index] for index in declared_names(module)}
    protected = WORD_TYPES | {'system'}
    if names & protected or {'with', 'object', 'class', 'label'}.intersection(module.keys):
        return set()
    for dependency, _ in module.imports:
        sources = [unit for unit in getattr(project, 'modules', ())
                   if unit.is_unit and unit.name == dependency]
        if len(sources) != 1 or public_names(sources[0]) & protected:
            return set()

    def unsupported(_index, _message):
        raise ValueError

    try:
        scopes = ScalarScopes(module, {kind: kind for kind in WORD_TYPES}, unsupported)
    except ValueError:
        return set()

    verified = set()
    for start in candidates:
        try:
            binding = scopes.resolve(start + 2)
        except ValueError:
            continue
        colon = binding.declaration + 1
        while module.keys[colon:colon + 1] == [',']:
            colon += 2
        directive = module.keys[colon + 3:colon + 4]
        if directive and directive[0] in STORAGE_DIRECTIVES:
            continue
        verified.add(start)
    return verified


def lower_byte_destinations(tokens, path, *, target=None, project=None):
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
    direct_words = direct_word_destinations(tokens, path, assignments, target, project) if assignments else set()
    edits, destinations = [], set()
    for i,close in assignments:
        direct = close == i+3 and tokens[i+2].kind == 'id'
        if ((not direct and word_fields.get(i) not in verified_fields) or
                (i and keys[i-1] in ('.', '@', '^'))):
            raise CompatibilityError(path, tokens[i], 'MP040',
                                     'Writable byte selectors require a named integer variable or Lo/Hi of an ordinary Word field')
        if i in direct_words:
            name = tokens[i + 2].text
            edits.append((tokens[i].start, tokens[close].end, f'System.PByte(@{name})[{INDEX[keys[i]]}]'))
        else:
            edits.append((tokens[i].start, tokens[i].end, 'MikroByteSlot'))
            edits.append((tokens[close].start, tokens[close].end, f', {INDEX[keys[i]]})^'))
        destinations.add(tokens[i].start)
    return edits, destinations
