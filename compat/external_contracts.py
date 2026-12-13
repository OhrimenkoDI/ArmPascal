"""Inspect EXTERNAL declarations and compare a narrow Pascal replacement interface.

This is a source contract preflight. It never binds binary symbols or validates
the implementation of a vendor library. Call compare() on preprocessed scopes.
"""
import argparse
import json
from pathlib import Path

from .preprocessor import preprocess
from .project import read_source, sha256
from .project_scope import SourceScope


SCALARS = {'byte', 'word', 'dword', 'boolean', 'integer', 'longint'}


def _scope(path, defines):
    text, _ = read_source(path)
    active, _ = preprocess(text, str(path), defines)
    return SourceScope(active, path, 'unit')


def inventory(scope):
    return [dict(kind=e.kind, name=e.token.text, declaration=list(e.signature),
                 line=e.external.line, column=e.external.column)
            for e in scope.exports(inspect_external=True) if e.external]


def _fail(scope, row, detail):
    scope.fail(scope.tokens.index(row.token), f'EXTERNAL contract {scope.name}.{row.token.text}: {detail}')


def _shape(scope, row, entries):
    signature = row.signature

    def reject():
        _fail(scope, row, 'expected direct scalar storage or a simple Pascal signature')

    if row.kind == 'var':
        if len(signature) != 1:
            reject()
        if signature[0] in SCALARS:
            return ('var', signature[0])
        definition = entries.get(signature[0])
        if definition is None or definition.kind != 'type' or not definition.record_definition:
            reject()
        return ('var', signature[0], _record(scope, definition, entries))
    if row.kind != 'routine' and not (row.kind == 'type' and signature[:1] == ('function',)):
        reject()
    kind, *tail = signature
    result = None
    if kind == 'function':
        if len(tail) < 2 or tail[-2] != ':' or tail[-1] not in SCALARS:
            reject()
        result = tail[-1]
        tail = tail[:-2]
    args = []
    if tail:
        if tail[0] != '(' or tail[-1] != ')':
            reject()
        names = set()
        group = []
        for key in [*tail[1:-1], ';']:
            if key != ';':
                group.append(key)
                continue
            if group.count(':') != 1:
                reject()
            colon = group.index(':')
            labels, spec = group[:colon], group[colon+1:]
            if not ((len(spec) == 1 and spec[0] in SCALARS) or spec == ['^', 'byte']):
                reject()
            if len(labels)%2 != 1 or any(k != ',' for k in labels[1::2]):
                reject()
            for name in labels[::2]:
                if (not name.isidentifier() or name in names
                        or name in {'var', 'const', 'out', 'constref', 'external'}):
                    reject()
                names.add(name)
                args.append(''.join(spec))
            group = []
    return (kind, tuple(args), result)


def _record(scope, row, entries):
    """Match plain field order and the full signatures behind callback fields."""
    tokens = row.record_definition
    if tokens[0] != 'record' or tokens[-1] != 'end':
        _fail(scope, row, 'expected a plain record')
    fields = []
    end = 1
    while end < len(tokens)-1:
        name = tokens[end]
        if (not name.isidentifier() or tokens[end+1] != ':'
                or any(name == previous for previous, _ in fields)):
            _fail(scope, row, 'expected one distinct record field per declaration')
        stop = next((i for i in range(end+2, len(tokens)-1) if tokens[i]==';'), len(tokens)-1)
        spec = tokens[end+2:stop]
        if len(spec)==1 and spec[0] in SCALARS:
            field = spec
        elif len(spec)==2 and spec[0]=='^' and spec[1] in entries and entries[spec[1]].kind=='type':
            callback = _shape(scope, entries[spec[1]], entries)
            if (callback[0]!='function' or callback[2]!='byte' or callback[1] not in
                    (('^byte',), ('^byte','byte'), ('^byte','word'), ('^byte','^byte'))):
                _fail(scope, row, 'unverified callback field')
            field = (*spec, callback)
        else:
            _fail(scope, row, 'expected scalar or named callback field')
        fields.append((name, field))
        end = stop+1
    if not fields:
        _fail(scope, row, 'empty record')
    return tuple(fields)


def _public(scope):
    if scope.imports:
        scope.fail(scope.uses_keyword, 'EXTERNAL contract does not resolve imported type names')
    entries = {}
    for entry in scope.exports(inspect_external=True):
        name = entry.token.text.lower()
        if name in entries:
            _fail(scope, entry, 'duplicate public name')
        if name in SCALARS:
            _fail(scope, entry, 'public name shadows a scalar type')
        entries[name] = entry
    # Do not silently drop malformed clauses such as "X: Word external;".
    accounted = {e.external.start for e in entries.values() if e.external}
    for i, key in enumerate(scope.keys):
        if key == 'implementation':
            break
        if key == 'external' and scope.tokens[i].start not in accounted:
            scope.fail(i, 'Unsupported EXTERNAL contract syntax')
    return entries


def compare(original, replacement):
    """Match only the named public EXTERNAL subset. Never infer ABI equivalence."""
    if original.name.lower() != replacement.name.lower():
        replacement.fail(1, 'EXTERNAL contract requires the same Pascal unit name')
    declarations = _public(original)
    required = [e for e in declarations.values() if e.external]
    if not required:
        original.fail(1, 'No public EXTERNAL declarations to check')
    available = _public(replacement)
    for entry in available.values():
        if entry.external:
            _fail(replacement, entry, 'the replacement still imports an external symbol')
    rows = []
    for entry in required:
        expected = _shape(original, entry, declarations)
        actual = available.get(entry.token.text.lower())
        if actual is None:
            _fail(original, entry, 'missing in replacement')
        if actual.kind != entry.kind:
            _fail(replacement, actual, 'different declaration kind')
        found = _shape(replacement, actual, available)
        if expected != found:
            _fail(replacement, actual, f'expected {expected!r}, found {found!r}')
        rows.append(dict(name=entry.token.text, shape=expected, originalLine=entry.token.line,
                         replacementLine=actual.token.line))
    return rows


def validate_contracts(mappings, inputs, sources, flags, known_flags):
    """Use exactly the active provider text and the same initial CPU and PLD flags."""
    for mapping in mappings:
        contract = mapping.get('externalContract')
        if contract is None:
            continue
        path = Path(contract['path'])
        raw, encoding = read_source(path)
        if sha256(raw.encode(encoding)) != contract['sha256']:
            raise ValueError(f'MPARM006: EXTERNAL declaration changed: {path}')
        # No include loader for excluded units. Reject active includes rather than
        # introduce untracked dependencies or change the project's search roots.
        active, info = preprocess(raw, str(path), flags, known_flags=known_flags)
        if info.get('fpuDirectives'):
            directive = info['fpuDirectives'][0]
            raise ValueError(f"{path}({directive['line']},{directive['column']}) Error: MP028: "
                             'FPUTYPE in excluded EXTERNAL declarations is not supported')
        provider = Path(mapping['source'])
        text = sources[inputs.index(provider)]
        matched = compare(SourceScope(active, path, 'unit'), SourceScope(text, provider, 'unit'))
        contract.update(checkedBinaryABI=False, checkedImplementation=False,
                        matchedDeclarations=matched, flags=sorted(flags),
                        activeDeclarationSha256=sha256(active.encode()),
                        activeReplacementSha256=sha256(text.encode()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('declaration', type=Path)
    parser.add_argument('--replacement', type=Path)
    parser.add_argument('--define', action='append', default=[])
    args = parser.parse_args()
    try:
        original = _scope(args.declaration, args.define)
        report = dict(unit=original.name, publicExternal=inventory(original),
                      checkedImplementation=False, checkedBinaryABI=False)
        if args.replacement:
            report['matchedDeclarations'] = compare(original, _scope(args.replacement, args.define))
    except (ValueError, OSError) as exc:
        parser.exit(1, str(exc)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
