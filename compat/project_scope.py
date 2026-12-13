"""Bounded legacy CLI scope: list public exports before importing any unit."""
from collections import defaultdict
from dataclasses import dataclass

from .frontend import CompatibilityError, Token, tokenize
from .ram_sections import SECTIONS as RAM_SECTIONS


SCALAR_ALIASES = {'byte', 'word', 'dword', 'longword', 'integer', 'longint', 'boolean'}
SECTIONS = {'const', 'type', 'var'}
ROUTINES = {'procedure', 'function'}


@dataclass(frozen=True)
class Export:
    owner: str
    token: Token
    kind: str
    scalar_alias: bool = False
    record_definition: tuple[str, ...] = ()
    # Set only by the explicit contract inspection path.
    external: Token | None = None
    signature: tuple[str, ...] = ()


class SourceScope:
    def __init__(self, source, path, kind):
        self.path = str(path)
        self.tokens = [t for t in tokenize(source, self.path) if t.kind not in ('space', 'comment')]
        self.keys = [t.text.lower() for t in self.tokens]
        if self.keys[:1] != [kind] or len(self.keys) < 3 or self.tokens[1].kind != 'id' or self.keys[2] != ';':
            self.fail(0, f'Expected {kind} NAME; in legacy CLI scope')
        self.name = self.tokens[1].text
        index = 4 if kind == 'unit' and self.keys[3:4] == ['interface'] else 3
        self.uses_keyword = index if self.keys[index:index+1] == ['uses'] else None
        self.imports = {}
        if self.uses_keyword is not None:
            index += 1
            while True:
                if index + 1 >= len(self.keys) or self.tokens[index].kind != 'id' or self.keys[index+1] not in {',', ';'}:
                    self.fail(index, 'Legacy CLI scope requires plain unit names in USES')
                if self.keys[index] in self.imports:
                    self.fail(index, 'Repeated unit in USES')
                self.imports[self.keys[index]] = index
                index += 2
                if self.keys[index-1] == ';':
                    break
        self.declarations_start = index

    def fail(self, index, message):
        token = self.tokens[min(index, len(self.tokens)-1)] if self.tokens else Token('', '', 0, 0, 1, 1)
        raise CompatibilityError(self.path, token, 'MP028', message)

    def declaration_end(self, start):
        closing = []
        for i in range(start, len(self.keys)):
            key = self.keys[i]
            if key in {'class', 'object', 'interface'}:
                self.fail(i, 'This public type needs a full declaration parser in legacy CLI scope')
            if key in {'(', '[', 'record'}:
                closing.append({'(': ')', '[': ']', 'record': 'end'}[key])
            elif key in {')', ']', 'end'}:
                if not closing or closing.pop() != key:
                    self.fail(i, 'Unbalanced public declaration')
            elif not closing:
                if key == ';':
                    return i
                if key == 'const' and self.keys[i-1:i+2] == ['^', 'const', 'char']:
                    continue
                if key in SECTIONS | {'implementation', 'begin', 'uses'}:
                    self.fail(i, 'Public declaration requires a semicolon')
        self.fail(start, 'Unterminated public declaration')

    def _storage_error(self, index, names):
        symbols = ', '.join(self.tokens[n].text for n in names)
        message = (f'Unsupported EXTERNAL storage for public variable(s) {symbols} '
                   f'in unit {self.name}. Provide a Pascal unit that defines the storage '
                   'and exclude the original declaration unit.')
        try:
            rows = [e for e in self.exports(inspect_external=True) if e.external]
        except CompatibilityError:
            # Keep the location of the first rejected binding, even if a later
            # one is malformed or has an unverified linker name.
            rows = []
        if len(rows) > 1:
            variables = sum(row.kind == 'var' for row in rows)
            message += (f' Public EXTERNAL imports: {variables} variable(s), '
                        f'{len(rows)-variables} routine(s). '
                        'Inspect with python -m compat.external_contracts.')
        self.fail(index, message)

    def exports(self, *, inspect_external=False):
        section = None
        i = self.declarations_start
        exports = []
        while i < len(self.keys):
            key = self.keys[i]
            if key == 'implementation':
                if self.keys[i+1:i+2] == ['uses']:
                    self.fail(i+1, 'Legacy unit USES must precede IMPLEMENTATION')
                return exports
            if key in SECTIONS:
                section = key
                i += 1
                continue
            if key in ROUTINES:
                end = self.declaration_end(i+2)
                if self.tokens[i+1].kind != 'id' or self.keys[i+2] not in {'(', ':', ';'}:
                    self.fail(i, 'Expected a named public procedure or function')
                ext = self.keys[end+1:end+3] == ['external', ';']
                exports.append(Export(self.name, self.tokens[i+1], 'routine',
                                      external=self.tokens[end+1] if ext and inspect_external else None,
                                      signature=tuple([key, *self.keys[i+2:end]]) if inspect_external else ()))
                i = end+1
                if ext:
                    i += 2  # ABI validation remains in the frontend/backend.
                section = None
                continue
            if section is None or self.tokens[i].kind != 'id':
                self.fail(i, 'Unsupported declaration in legacy CLI public interface')
            names = [i]
            j = i+1
            while section == 'var' and self.keys[j:j+1] == [','] and j+1 < len(self.keys) and self.tokens[j+1].kind == 'id':
                names.append(j+1)
                j += 2
            separator = {'const': {':', '='}, 'type': {'='}, 'var': {':'}}[section]
            if j >= len(self.keys) or self.keys[j] not in separator:
                self.fail(j, 'Expected a public declaration separator')
            end = self.declaration_end(j+1)
            # EXTERNAL follows the declaration terminator. It is not the next
            # variable name. Never turn a vendor import into local zeroed RAM.
            external = None
            if (section == 'var' and self.keys[end+1:end+2] == ['external']
                    and self.keys[end+2:end+3] not in ([':'], [','])):
                if not inspect_external:
                    self._storage_error(end+1, names)
                if self.keys[end+2:end+3] != [';']:
                    self.fail(end+1, 'Expected plain EXTERNAL without a linker alias')
                external = self.tokens[end+1]
            if section == 'var' and self.keys[end+1:end+2] == ['absolute']:
                # After the type's semicolon, MikroE permits a placement clause.
                # The frontend validates the address, memory region and qualifiers.
                end = self.declaration_end(end+2)
                while (self.keys[end+1:end+2] in (['volatile'], ['sfr'], ['far'])
                       and self.keys[end+2:end+3] == [';']):
                    end += 2
            if (section == 'var' and self.keys[end+1:end+2] == ['section']
                    and self.keys[end+3:end+4] == [';']
                    and self.tokens[end+2].kind == 'literal'
                    and self.tokens[end+2].text[1:-1] in RAM_SECTIONS):
                end += 3  # Target and storage semantics are checked by the frontend.
            scalar = section == 'type' and end == j+2 and self.keys[j+1] in SCALAR_ALIASES
            definition = self.keys[j+1:end]
            is_record = section == 'type' and (definition[:1] == ['record'] or
                                                 definition[:2] == ['packed', 'record'])
            record = tuple(definition) if is_record else ()
            signature = tuple(definition) if inspect_external and section in ('var', 'type') else ()
            exports.extend(Export(self.name, self.tokens[n], section, scalar, record, external, signature)
                           for n in names)
            if external:
                end += 2
            if section == 'type' and self.keys[j+1:j+2] == ['(']:
                # Enum members enter the public value namespace. Parenthesized
                # subrange bounds and explicit enum ordinals are unverified.
                for n in range(j+2, end, 2):
                    if n+1 >= end or self.tokens[n].kind != 'id' or self.keys[n+1] != (')' if n+2 == end else ','):
                        self.fail(n, 'Only plain enumerators are supported in legacy CLI scope')
                    exports.append(Export(self.name, self.tokens[n], 'enum member'))
            i = end+1
        self.fail(i, 'Missing IMPLEMENTATION in source unit')


def plan_imports(sources, paths):
    main = SourceScope(sources[0], paths[0], 'program')
    units = {}
    public = defaultdict(list)
    for source, path in zip(sources[1:], paths[1:]):
        unit = SourceScope(source, path, 'unit')
        key = unit.name.lower()
        if key in units or key == main.name.lower() or key == 'system':
            unit.fail(1, 'Conflicting source module name: ' + unit.name)
        units[key] = unit
        for export in unit.exports():
            public[export.token.text.lower()].append(export)
    for name, exports in public.items():
        if any(export.kind == 'type' for export in exports):
            for i in range(main.declarations_start, len(main.keys)-1):
                if main.keys[i-1] in {'type', ';'} and main.keys[i:i+2] == [name, '=']:
                    main.fail(i, 'Main declaration conflicts with a public CLI type: ' + name)
        if len(exports) == 1:
            continue
        owners = {export.owner.lower() for export in exports}
        description = f'{name} ({", ".join(export.owner for export in exports)})'
        if len(owners) != len(exports) or any(export.kind != 'type' for export in exports):
            last = units[exports[-1].owner.lower()]
            last.fail(last.tokens.index(exports[-1].token), 'Conflicting public CLI declarations: ' + description)
        explicit_owners = len(owners & main.imports.keys())
        selected_scalar = explicit_owners == 1 and all(export.scalar_alias for export in exports)
        # Identical record declarations remain distinct types in their own units.
        # With no root reference, implicit imports cannot choose between them.
        record = exports[0].record_definition
        unused_record = (record and not explicit_owners and name not in main.keys[main.declarations_start:]
                         and all(export.record_definition == record for export in exports))
        if not (selected_scalar or unused_record):
            main.fail(main.uses_keyword or 1, 'Ambiguous public CLI type; select one scalar alias via USES: ' + description)
        for unit in units.values():
            if len(owners & unit.imports.keys()) <= 1:
                continue
            if not unused_record or name in unit.keys[unit.declarations_start:]:
                unit.fail(unit.uses_keyword, 'Ambiguous type in unit USES: ' + description)

    implicit = [unit.name for name, unit in units.items() if name not in main.imports]
    if not implicit:
        return 0, '', implicit
    names = ', '.join(implicit)
    if main.uses_keyword is not None:
        # FPC gives priority to the last USES unit. Put explicit imports last
        # so the single explicitly selected scalar type wins.
        return main.tokens[main.uses_keyword].end, f' {names},', implicit
    return main.tokens[2].end, f' uses {names};', implicit
