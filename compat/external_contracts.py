"""Inspect EXTERNAL declarations and compare a narrow Pascal replacement interface.

This is a source contract preflight. It never binds binary symbols or validates
the implementation of a vendor library. Call compare() on preprocessed scopes.
"""
import argparse
import json
from pathlib import Path

from .frontend import CompatibilityError, Token
from .preprocessor import IDENTIFIER, preprocess
from .project import read_source, sha256
from .project_scope import SourceScope


SCALARS = {'byte', 'word', 'dword', 'boolean', 'integer', 'longint', 'char'}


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


_PUBLIC_POINTER_BASES = {'byte', 'word', 'dword', 'integer'}


def _local_aliases(scope, entries):
    return {name: ('alias', scope.name.lower(), name, entry.signature[0])
            for name, entry in entries.items() if entry.kind == 'type'
            and len(entry.signature) == 1 and entry.signature[0] in SCALARS}


def _compound_parameter(scope, row, entries, aliases, spec):
    """Ordinary Pascal calls only. Do not infer the layout of EXTERNAL parameters."""
    if len(spec) == 2 and spec[0] == '^' and spec[1] in _PUBLIC_POINTER_BASES:
        return '^' + spec[1]
    definition = entries.get(spec[0]) if len(spec) == 1 else None
    if definition is None or definition.kind != 'type':
        _fail(scope, row, 'expected a direct scalar pointer or a local named type')

    def record(name, declaration):
        layout = _record(scope, declaration, entries, aliases, plain=True)
        return ('record', scope.name.lower(), name, layout)

    if definition.record_definition:
        return record(spec[0], definition)
    signature = definition.signature
    if len(signature) != 2 or signature[0] != '^':
        _fail(scope, definition, 'expected a direct scalar alias, plain record or one named pointer')
    target = signature[1]
    pointee = entries.get(target)
    if target in _PUBLIC_POINTER_BASES:
        base = target
    elif target in aliases and target in entries and aliases[target][3] in _PUBLIC_POINTER_BASES:
        base = aliases[target]
    elif pointee is not None and pointee.record_definition:
        base = record(target, pointee)
    else:
        _fail(scope, definition, 'unsupported or unresolved pointer target')
    return ('pointer', scope.name.lower(), spec[0], base)


def _shape(scope, row, entries, aliases, *, public_records=None):
    signature = row.signature

    def reject():
        _fail(scope, row, 'expected direct scalar storage or a simple Pascal signature')

    if row.kind == 'var':
        if len(signature) != 1:
            reject()
        if signature[0] in SCALARS or signature[0] in aliases:
            return ('var', aliases.get(signature[0], signature[0]))
        definition = entries.get(signature[0])
        if definition is None or definition.kind != 'type' or not definition.record_definition:
            reject()
        return ('var', signature[0], _record(scope, definition, entries, aliases))
    if row.kind != 'routine' and not (row.kind == 'type' and signature[:1] == ('function',)):
        reject()
    kind, *tail = signature
    result = None
    if kind == 'function':
        if len(tail) < 2 or tail[-2] != ':' or (tail[-1] not in SCALARS and tail[-1] not in aliases):
            reject()
        result = aliases.get(tail[-1], tail[-1])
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
            if len(spec) == 1 and (spec[0] in SCALARS or spec[0] in aliases):
                argument = aliases.get(spec[0], spec[0])
            elif spec == ['^', 'byte']:
                argument = '^byte'
            elif public_records is not None:
                # The ARM symbol alone cannot distinguish by-value from VAR,
                # PACKED from natural layout, or two identically named records.
                by_ref = labels[:1] == ['var']
                if by_ref:
                    labels = labels[1:]
                if len(spec)==1 and spec[0] in public_records:
                    owner, symbols = public_records[spec[0]]
                    declaration = symbols[spec[0]]
                    packed = declaration.record_definition[0]=='packed'
                    if packed and not by_ref:
                        from .records import plain_packed_value
                        if not plain_packed_value(declaration.record_definition[2:-1]):
                            _fail(scope, row, 'packed value parameters require direct Byte/Word/DWord fields up to 16 bytes or var')
                    layout = _record(owner, declaration, symbols, _local_aliases(owner, symbols),
                                     plain=True, packed=packed)
                    argument = ('packed-record' if packed else 'record', owner.name.lower(), spec[0], layout)
                    if by_ref:
                        argument = ('var', argument)
                elif by_ref:
                    reject()
                else:
                    argument = _compound_parameter(scope, row, entries, aliases, spec)
            else:
                reject()
            if len(labels)%2 != 1 or any(k != ',' for k in labels[1::2]):
                reject()
            for name in labels[::2]:
                if (not name.isidentifier() or name in names
                        or name in {'var', 'const', 'out', 'constref', 'external'}):
                    reject()
                names.add(name)
                args.append(argument)
            group = []
    return (kind, tuple(args), result)


def _record(scope, row, entries, aliases, *, plain=False, packed=False):
    """Match plain field order and the full signatures behind callback fields."""
    tokens = row.record_definition
    if packed:
        tokens = tokens[1:]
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
        elif plain and len(spec)==1 and spec[0] in aliases and spec[0] in entries:
            field = aliases[spec[0]]
        elif plain:
            _fail(scope, row, 'expected a scalar field or a direct local scalar alias')
        elif len(spec)==2 and spec[0]=='^' and spec[1] in entries and entries[spec[1]].kind=='type':
            callback = _shape(scope, entries[spec[1]], entries, aliases)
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


def _imports(original, replacement, dependencies):
    """Check every reachable USES edge. Expose direct aliases and named records with their defining scope."""
    units = {}
    for unit in dependencies:
        key = unit.name.lower()
        if key in units or key == original.name.lower():
            unit.fail(1, 'Duplicate unit in EXTERNAL contract inputs')
        units[key] = unit
    cache = {}
    visiting = {original.name.lower()}

    def visit(scope, local):
        visible = set(local)
        aliases = {}
        records = {name:(scope, local) for name, entry in local.items() if entry.record_definition}
        for key, index in scope.imports.items():
            if key in visiting:
                scope.fail(index, f'Cyclic USES in EXTERNAL contract: {key}')
            if key not in units:
                scope.fail(index, f'EXTERNAL contract needs active source for USES unit {key}')
            if key not in cache:
                imported = units[key]
                entries = _public(imported)
                visiting.add(key)
                visit(imported, entries)
                visiting.remove(key)
                cache[key] = entries
            for name, entry in cache[key].items():
                if entry.external:
                    _fail(units[key], entry, 'an imported unit still requires EXTERNAL')
                if name in visible:
                    scope.fail(index, f'Ambiguous public name in EXTERNAL contract: {name}')
                visible.add(name)
                if entry.kind == 'type' and len(entry.signature) == 1 and entry.signature[0] in SCALARS:
                    aliases[name] = ('alias', key, name, entry.signature[0])
                if entry.record_definition:
                    records[name] = (units[key], cache[key])
        return aliases, records

    declarations, available = _public(original), _public(replacement)
    old_types = visit(original, declarations)
    new_types = visit(replacement, available)
    return declarations, available, old_types, new_types


def compare(original, replacement, dependencies=()):
    """Match all public EXTERNAL declarations. Never infer ABI equivalence."""
    return _compare(original, replacement, dependencies, None)


def compare_routines(original, replacement, names, dependencies=()):
    """Separate whole-unit migration audit. Does not satisfy an EXTERNAL contract."""
    try:
        return _compare(original, replacement, dependencies, tuple(names))
    except CompatibilityError as exc:
        if 'EXTERNAL contract' not in exc.message:
            raise
        # The same bounded parser validates both contracts. Keep source coordinates
        # while making the selected policy explicit in user-facing diagnostics.
        token = Token('', '', 0, 0, exc.line, exc.column)
        message = exc.message.replace('EXTERNAL contract', 'Public routine contract')
        raise CompatibilityError(exc.path, token, exc.code, message) from exc


def _compare(original, replacement, dependencies, names):
    if original.name.lower() != replacement.name.lower():
        replacement.fail(1, 'EXTERNAL contract requires the same Pascal unit name')
    declarations, available, (old_types, old_records), (new_types, new_records) = _imports(original, replacement, dependencies)
    if names is None:
        required = [e for e in declarations.values() if e.external]
        if not required:
            original.fail(1, 'No public EXTERNAL declarations to check')
    else:
        old_types.update(_local_aliases(original, declarations))
        new_types.update(_local_aliases(replacement, available))
        for name in names:
            if not IDENTIFIER.fullmatch(name):
                original.fail(1, f'Invalid Pascal routine name: {name!r}')
        keys = [name.lower() for name in names]
        if not keys or len(set(keys)) != len(keys):
            original.fail(1, 'Expected one or more distinct public routine names')
        required = []
        for key in keys:
            entry = declarations.get(key)
            if entry is None:
                original.fail(1, f'Public routine not found: {key}')
            if entry.external or entry.kind != 'routine':
                _fail(original, entry, 'expected an ordinary public routine')
            required.append(entry)
    for entry in available.values():
        if entry.external:
            _fail(replacement, entry, 'the replacement still imports an external symbol')
    missing = [entry for entry in required if entry.token.text.lower() not in available]
    if missing:
        _fail(original, missing[0], f'missing in replacement ({len(missing)} of {len(required)} required names absent)')
    rows = []
    for entry in required:
        expected = _shape(original, entry, declarations, old_types, public_records=old_records if names is not None else None)
        actual = available[entry.token.text.lower()]
        if actual.kind != entry.kind:
            _fail(replacement, actual, 'different declaration kind')
        found = _shape(replacement, actual, available, new_types, public_records=new_records if names is not None else None)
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
        original = SourceScope(active, path, 'unit')
        replacement = SourceScope(text, provider, 'unit')
        dependencies = []
        if original.imports or replacement.imports:
            # Only active inputs already covered by mparm's hash and selection checks.
            dependencies = [SourceScope(source, name, 'unit')
                            for name, source in zip(inputs[1:], sources[1:], strict=True) if name != provider]
        matched = compare(original, replacement, dependencies)
        contract.update(checkedBinaryABI=False, checkedImplementation=False,
                        matchedDeclarations=matched, flags=sorted(flags),
                        activeDeclarationSha256=sha256(active.encode()),
                        activeReplacementSha256=sha256(text.encode()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('declaration', type=Path)
    parser.add_argument('--replacement', type=Path)
    parser.add_argument('--dependency', type=Path, action='append', default=[],
                        help='Additional Pascal source for USES resolution during comparison')
    parser.add_argument('--define', action='append', default=[])
    args = parser.parse_args()
    if args.dependency and not args.replacement:
        parser.error('--dependency requires --replacement')
    try:
        original = _scope(args.declaration, args.define)
        report = dict(unit=original.name, publicExternal=inventory(original),
                      checkedImplementation=False, checkedBinaryABI=False)
        if args.replacement:
            dependencies = [_scope(path, args.define) for path in args.dependency]
            report['matchedDeclarations'] = compare(original, _scope(args.replacement, args.define), dependencies)
    except (ValueError, OSError) as exc:
        parser.exit(1, str(exc)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
