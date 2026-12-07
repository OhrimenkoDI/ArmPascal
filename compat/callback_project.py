"""Conservative callback visibility for a complete set of source modules.

No global union of names is used for lowering: only direct USES interfaces are
visible, and implementation imports become visible after IMPLEMENTATION.
"""
from dataclasses import dataclass


def headers(tokens):
    keys = [t.text.lower() for t in tokens]
    result = []
    for i, key in enumerate(keys[:-1]):
        if key not in ('function', 'procedure') or keys[i+1] != '(':
            continue
        depth, close = 1, i+2
        while close < len(keys) and depth:
            if keys[close] == '(': depth += 1
            if keys[close] == ')': depth -= 1
            if depth: close += 1
        end = next((j for j in range(close+1, len(keys)) if keys[j] == ';'), len(keys))
        result.append((i, close, end))
    return result


@dataclass
class Module:
    tokens: list
    path: str

    def __post_init__(self):
        from .strings import declaration_names
        self.keys = keys = [t.text.lower() for t in self.tokens]
        self.name = keys[1] if len(keys) > 1 else ''
        self.boundary = keys.index('implementation') if 'implementation' in keys else 0
        self.is_unit = bool(keys and keys[0] == 'unit')
        found = headers(self.tokens)
        named = {keys[i-2]: i-2 for i, _, _ in found if i >= 2 and keys[i-1] == '='}
        active = any('^' in keys[i:end] for i, _, end in found) or any(
            keys[i] == '^' and keys[i+1] in named for i in range(len(keys)-1))
        self.types = named if active else {}
        self.imports = []
        for i, key in enumerate(keys):
            if key == 'uses':
                end = next((j for j in range(i+1, len(keys)) if keys[j] == ';'), len(keys))
                for j in range(i+1, end):
                    if self.tokens[j].kind == 'id': self.imports.append((keys[j], i))
        self.declarations = []
        from .records import parameter_regions
        parameter_spans = [(a, b) for a, b, _ in parameter_regions(self.tokens)]
        parameter_spans.extend((i+2, close) for i, close, _ in found)
        for i, key in enumerate(keys[:-1]):
            if key == ':' and not any(a <= i < b for a, b in parameter_spans):
                self.declarations.extend(declaration_names(self.tokens, i))
            if key in ('function', 'procedure', 'operator') and self.tokens[i+1].kind == 'id':
                self.declarations.append(i+1)
            if key == '=' and i > 1 and keys[i-2] in ('type', 'const', ';'):
                self.declarations.append(i-1)

    def public(self, index):
        return self.is_unit and 0 < index < self.boundary


class CallbackProject:
    def __init__(self, sources, paths):
        from .frontend import tokenize
        self.modules = [Module([t for t in tokenize(s, str(p)) if t.kind not in ('space', 'comment')], str(p))
                        for s, p in zip(sources, paths)]
        self.all_types = {name for m in self.modules for name in m.types}

    def context(self, tokens, path):
        from .frontend import CompatibilityError
        from .strings import declaration_names
        local = Module(tokens, path)
        types, variables, declarations = {}, {}, {}

        def add(table, name, owner, index, available):
            value = (owner, index, available)
            if value not in table.setdefault(name, []): table[name].append(value)

        def callback_variables(module):
            keys = module.keys
            for i in range(2, len(keys)-1):
                if keys[i] in self.all_types and keys[i-2:i] == [':', '^']:
                    for n in declaration_names(module.tokens, i-2):
                        yield keys[n], n

        for dependency, position in local.imports:
            matches = [m for m in self.modules if m.name == dependency and m.is_unit]
            if len(matches) > 1:
                raise CompatibilityError(path, tokens[position], 'MP018', 'Duplicate source unit names in callback project')
            if not matches: continue  # Unrelated RTL/ordinary units retain their existing handling.
            module = matches[0]
            available = local.boundary if local.public(position) is False and local.is_unit else 0
            for name, index in module.types.items():
                if module.public(index): add(types, name, module.name, index, available)
            for name, index in callback_variables(module):
                if module.public(index): add(variables, name, module.name, index, available)
            for index in module.declarations:
                if module.public(index): add(declarations, module.keys[index], module.name, index, available)
        return types, variables, declarations, self.all_types, {m.name for m in self.modules}
