"""Check ordinary Pascal routines when an entire mparm source unit is replaced.

This independent read-only audit never satisfies or disables --external-contract.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from .device_flags import KNOWN_PREDEFINED, predefined_flags
from .external_contracts import compare_routines, inventory
from .mparm import _check_extra_units, _program_calls, _same_unit
from .preprocessor import flags_from_pld, preprocess
from .project import build_inputs, read_source, resolved_exclusions, sha256
from .project_scope import SourceScope
from .targets import get_target


def _check(condition, detail):
    if not condition:
        raise ValueError(f'MPARM006: Public routine audit: {detail}')


def _select(project, excluded, provider, search, units, defines_files):
    sources, plds, _, meta = build_inputs(project, [excluded], search)
    matches = resolved_exclusions(meta)
    _check(len(matches) == 1, f'expected one existing excluded unit: {excluded}')
    _, old = matches[0]
    _check(old.suffix.lower() in ('.mpas', '.pas'), f'expected a Pascal declaration unit: {old}')
    _check(provider.suffix.lower() == '.mpas' and provider.is_file(), f'expected a Pascal provider: {provider}')
    paths = [*sources, old, provider]
    for i, path in enumerate(paths):
        _check(not any(path.samefile(other) for other in paths[:i]), f'duplicate source: {path}')
    extra = [Path(unit).resolve() for unit in units]
    for path in extra:
        _check(path.suffix.lower() in ('.pas', '.mpas') and path.is_file(), f'expected Pascal --unit: {path}')
    if extra:
        try:
            _check_extra_units([dict(source=str(path)) for path in extra],
                               [dict(source=str(provider))], meta, sources)
        except ValueError as exc:
            raise ValueError(f'MPARM006: Public routine audit: {exc}') from exc
    for operand in defines_files:
        path = Path(operand).resolve()
        _check(path.suffix.lower() == '.pld' and path.is_file(), f'expected a PLD file: {path}')
        if path not in plds:
            plds.append(path)
    return sources, plds, meta, old, extra


def _artifacts(elf, snapshot, binary, assembly):
    """Regenerate the two products from the same ELF in an isolated directory."""
    from apc import backend
    toolchain = backend()
    tools = Path(toolchain.tools({})['armGnuBin'])
    with tempfile.TemporaryDirectory() as work:
        (Path(work)/elf.name).write_bytes(snapshot)
        try:
            toolchain.checked([tools/'arm-none-eabi-objcopy.exe','-O','binary',elf.name,'image.bin'],work)
            code = toolchain.checked([tools/'arm-none-eabi-objdump.exe','-d',elf.name],work)
        except (RuntimeError,subprocess.TimeoutExpired) as exc:
            raise ValueError(f'MPARM006: Cannot inspect ELF: {exc}') from exc
        _check((Path(work)/'image.bin').read_bytes() == binary, 'BIN differs from ELF')
        _check(code.splitlines() == assembly.decode('ascii').splitlines(), 'disassembly differs from ELF')
    return code


# FPC link names after scalar lowering in MikroTypes and pointer translation.
# Never fall back to a name prefix when a new source shape is introduced.
_LINK_TYPES = {
    'byte':'BYTE', 'word':'WORD', 'dword':'LONGWORD', 'integer':'SMALLINT',
    'longint':'LONGINT', 'char':'CHAR', 'boolean':'LONGBOOL',
    '^byte':'PBYTE', '^word':'PWORD', '^dword':'PLONGWORD', '^integer':'PSMALLINT',
}


def _link_type(spec):
    # compare_routines has already checked alias owner, name and definition.
    # FPC emits the underlying scalar in the external symbol.
    if isinstance(spec, tuple) and len(spec)==2 and spec[0]=='var':
        record = spec[1]
        _check(isinstance(record, tuple) and len(record)==4 and record[0] in ('record','packed-record'),
               f'unverified VAR type: {record!r}')
        return record[2].upper()
    if isinstance(spec, tuple) and len(spec)==4:
        kind, _, name, definition = spec
        if kind in ('record','packed-record'):
            return name.upper()
        if kind == 'pointer':
            # lower_pointers rewrites ^Word to System.PWord even in a type
            # definition. An identifier after ^ retains the named pointer type.
            if isinstance(definition, tuple) and definition[0] in ('record','alias'):
                return name.upper()
            spec = '^'+definition
        elif kind == 'alias':
            spec = definition
    _check(isinstance(spec,str) and spec in _LINK_TYPES, f'unverified linker type: {spec!r}')
    return _LINK_TYPES[spec]


def _record_owners(matched):
    owners = {}
    for entry in matched:
        for spec in entry['shape'][1]:
            if isinstance(spec, tuple) and spec[0] in ('var','pointer'):
                spec = spec[-1]
            if isinstance(spec, tuple) and spec[0] in ('record','packed-record'):
                owners[spec[2]] = spec[1]
    return owners


def _link_symbol(unit, entry):
    kind, args, result = entry['shape']
    _check((kind=='function' and result is not None) or (kind=='procedure' and result is None),
           f"unverified routine kind: {entry['name']}")
    symbol = unit.upper() + '_$$_' + entry['name'].upper()
    symbol += ''.join('$'+_link_type(arg) for arg in args)
    if result is not None:
        symbol += '$$'+_link_type(result)
    return symbol


def _call_paths(scope, matched, parents):
    """Distinguish a reachable private overload from the required public entry."""
    paths = {}
    locations = {row.token.text.lower():row.token for row in scope.exports(inspect_external=True)}
    for entry in matched:
        name = entry['name']
        required = _link_symbol(scope.name, entry)
        if required not in parents:
            token = locations[name.lower()]
            alternatives = [symbol for symbol in parents
                            if symbol.partition('_$$_')[2].partition('$')[0] == name.upper()]
            detail = ', '.join(sorted(alternatives)) or 'none'
            raise ValueError(f'{scope.path}({token.line},{token.column}) Error: MPARM006: '
                             f'expected one reachable call target for {name} ({required}), found {detail}')
        chain = [required]
        while parents[chain[-1]] is not None:
            chain.append(parents[chain[-1]])
        paths[name] = chain[::-1]
    return paths


def _linked(marker, report, project, scopes, original, provider, receipt, read, pending):
    """Match mparm inputs and require a unique reachable symbol for every selected name."""
    # During compilation the marker must not exist, even transiently. Use the
    # actual in-memory result and reserve markerSha256 for independent rechecks.
    raw = read(marker) if pending is None else None
    data = json.loads(raw) if pending is None else pending
    _check(data['status'] == 'passed' and data['target'] == report['target'], 'unexpected build status or CPU')
    recorded = data['legacyProject']
    _check(all(recorded[key] == value for key, value in project.items()), 'different project or source selection')
    extra = report.get('extraUnits', [])
    added = [row['source'] for row in extra] + [str(provider)]
    _check(recorded['additionalSources'] == added, 'additional Pascal sources differ or are out of order')
    _check(not any(Path(path).is_relative_to(marker.parent) for path in added),
           'additional Pascal source inside build output')
    driver = data['mparmInvocation']
    _check(driver.get('extraUnits', []) == extra, 'extraUnits differ from selected --unit dependencies')
    args = driver['driverArguments']
    replay = [*args, '--', *driver['legacyArguments']]
    _check(sha256(json.dumps(replay,separators=(',',':')).encode('ascii')) == driver['argumentsSha256'],
           'mparm argument hash mismatch')
    recorded_units = [arg for arg in args if arg.partition('=')[0] == '--unit']
    _check(recorded_units == ['--unit='+row['source'] for row in extra],
           'mparm replay has different --unit dependencies')
    _check(driver['projectSha256'] == project['sha256'], 'project hash mismatch')
    _check(data['preprocessing']['flags'] == report['flags'], 'preprocessor flags differ')
    rules = driver['vendorUnits']
    _check(len(rules) == 1 and 'externalContract' not in rules[0], 'expected one whole-unit replacement')
    rule = rules[0]
    _check(rule['source'] == str(provider) and rule['sha256'] == receipt[provider] and
           rule['unit'].lower() == report['unit'].lower(), 'different replacement')
    providers = [arg for arg in args if arg.partition('=')[0] == '--emcl-unit']
    _check(providers == [f"--emcl-unit={rule['library']}={provider}"], 'mparm replay has a different provider')
    resolved = driver['resolvedInputs']
    _check(not resolved['includes'], 'active INCLUDE is unsupported')
    for key, paths in (('sources', [*project['sources'],*added]), ('definesFiles', report['definesFiles'])):
        expected = [(name,receipt[Path(name)]) for name in paths]
        _check([(row['path'],row['sha256']) for row in resolved[key]] == expected, f'{key} changed since build')

    # Source fixes in an unrelated caller are recorded, not certified. Never
    # infer an unchanged API if the provider or an imported unit was rewritten.
    needed = {scopes[-1].name.lower()}
    pending = [*original.imports, *scopes[-1].imports]
    units = {scope.name.lower():scope for scope in scopes[1:]}
    while pending:
        name = pending.pop()
        if name not in needed:
            needed.add(name)
            pending.extend(units[name].imports)
    protected = {Path(units[name].path) for name in needed}
    for fix in data['sourceFixes']:
        _check(Path(fix['source']) not in protected, f"source fix on contract dependency: {fix['source']}")

    elf = Path(data['elf'])
    _check(elf == marker.parent/(scopes[0].name+'.elf'), 'unexpected ELF path')
    snapshot = read(elf)
    binary = read(elf.with_suffix('.bin'))
    _check(sha256(binary) == data['sha256'], 'image hash mismatch')
    assembly = read(elf.with_suffix('.disasm.txt'))
    code = _artifacts(elf,snapshot,binary,assembly)
    translated = [(None,None,dict(kind='unit' if i else 'program', unit=scope.name))
                  for i,scope in enumerate(scopes)]
    _, parents = _program_calls(translated,code)
    paths = _call_paths(scopes[-1], report['matchedRoutines'], parents)
    linked = dict(elfSha256=sha256(snapshot), imageSha256=data['sha256'],
                profile=data['profile'], argumentsSha256=driver['argumentsSha256'],
                disassemblySha256=sha256(assembly), library=rule['library'], callPaths=paths,
                sourceFixes=data['sourceFixes'])
    if raw is not None:
        linked['markerSha256'] = sha256(raw)
    return linked


def audit(project, excluded, replacement, names=None, *, search=(), units=(), defines_files=(),
          expected=None, result=None, _pending=None):
    """Compare a named API, or all ordinary public routines when names is None."""
    provider = Path(replacement).resolve()
    search, units, defines_files = tuple(search), tuple(units), tuple(defines_files)
    selected = _select(project, excluded, provider, search, units, defines_files)
    sources, plds, meta, old, extra = selected
    receipt = {Path(meta['path']):meta['sha256']}

    def read(path):
        raw = path.read_bytes()
        _check(path not in receipt, f'duplicate audit input: {path}')
        receipt[path] = sha256(raw)
        return raw

    def text(path):
        value, encoding = read_source(path)
        receipt[path] = sha256(value.encode(encoding))
        return value

    target = get_target(meta['device']).name
    flags = predefined_flags(target)
    for path in plds:
        flags.update(flags_from_pld(text(path), str(path)))

    def scope(path, kind='unit'):
        active, info = preprocess(text(path), str(path), flags, known_flags=KNOWN_PREDEFINED)
        if info.get('fpuDirectives'):
            directive = info['fpuDirectives'][0]
            raise ValueError(f"{path}({directive['line']},{directive['column']}) Error: MP028: "
                             'FPUTYPE unsupported in public routine audit')
        return SourceScope(active, path, kind)

    original, own = scope(old), scope(provider)
    if not _same_unit(provider.stem,own.name):
        own.fail(1, 'Public routine provider name differs from filename')
    dependencies = [scope(path) for path in sources[1:]]
    for path in extra:
        unit = scope(path)
        if not _same_unit(path.stem,unit.name):
            unit.fail(1, f'--unit declares {unit.name} but filename stem is {path.stem}')
        dependencies.append(unit)
    program = scope(sources[0], 'program')
    declared = [e.token.text for e in original.exports(inspect_external=True)
                if e.kind == 'routine' and not e.external]
    requested = declared if names is None else list(names)
    matched = compare_routines(original,own,requested,dependencies)
    checked = {r['name'].lower() for r in matched}
    # mparm imports all active CLI units into the program. A sibling outside
    # either USES closure can still conflict with a selected public routine.
    records = _record_owners(matched)
    referenced = set(program.keys[program.declarations_start:])
    for dependency in dependencies:
        for entry in dependency.exports(inspect_external=True):
            key = entry.token.text.lower()
            owner = records.get(key)
            if owner and dependency.name.lower()!=owner:
                # plan_imports may allow identical unused records in two units.
                # A reference in the program or an explicit owner rules that out.
                if key in referenced or owner in program.imports or dependency.name.lower() in program.imports:
                    dependency.fail(dependency.tokens.index(entry.token),
                                    f'Ambiguous public CLI record: {entry.token.text} ({owner}, {dependency.name})')
            if key in checked:
                dependency.fail(dependency.tokens.index(entry.token),
                                f'Conflicting public CLI declarations: {entry.token.text} '
                                f'({dependency.name}, {own.name})')
    report = dict(mode='ordinary-public-routines', unit=original.name, target=target, flags=sorted(flags),
                  declaration=str(old), replacement=str(provider), project=meta['path'], definesFiles=list(map(str,plds)),
                  inputs=[dict(path=str(p),sha256=h) for p,h in receipt.items()],
                  matchedRoutines=matched, omittedRoutines=[n for n in declared if n.lower() not in checked],
                  excludedExternal=[row['name'] for row in inventory(original)], checkedExternal=False,
                  checkedImplementation=False, checkedBinaryABI=False)
    if extra:
        # Keep the no-extra-unit preflight digest stable. Record order separately
        # from the manifest because mparm always appends these before the provider.
        report['extraUnits'] = [dict(source=str(p),unit=p.stem,sha256=receipt[p]) for p in extra]
        report['searchPaths'] = meta['searchPaths']
    digest = sha256(json.dumps(report,sort_keys=True,separators=(',',':')).encode())
    report['contractSha256'] = digest
    if expected is not None:
        _check(re.fullmatch('[a-fA-F0-9]{64}',expected) and expected.lower()==digest, 'contract hash mismatch')
    if result is not None:
        _check(expected is not None, '--build-result requires the preflight --expect-sha256')
        try:
            report['linked'] = _linked(Path(result).resolve(),report,meta,[program,*dependencies,own],
                                       original,provider,receipt,read,_pending)
        except (KeyError,IndexError,TypeError,AttributeError,json.JSONDecodeError) as exc:
            raise ValueError(f'MPARM006: Invalid mparm result: {exc}') from exc
    _check(_select(project, excluded, provider, search, units, defines_files)==selected, 'source selection changed during audit')
    for path, digest in receipt.items():
        _check(sha256(path.read_bytes())==digest,f'input changed during audit: {path}')
    return report


def check_build(metadata, project, selection, *, marker=None, pending=None):
    """Run under the project lock, first before translation and again before publication."""
    rule, = metadata['vendorUnits']
    contract = rule['publicContract']
    if pending is None:
        expected = contract['expectedSha256']
    else:
        expected = contract['contractSha256']
        _check(marker is not None and not marker.exists(), 'premature build result')
    report = audit(project['path'],contract['excludedUnit'],rule['source'],contract['routines'],
                   search=selection.cli_search,units=[row['source'] for row in metadata.get('extraUnits',())],
                   defines_files=[path for _,path in selection.extra_plds],
                   expected=expected,result=marker,_pending=pending)
    hashes = {entry['path']:entry['sha256'] for entry in report['inputs']}
    _check(report['declaration']==contract['path'] and hashes.get(contract['path'])==contract['sha256'],
           'excluded declaration changed')
    if pending is None:
        contract['contractSha256'] = report['contractSha256']
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('project',type=Path)
    parser.add_argument('--exclude-unit',required=True)
    parser.add_argument('--replacement',type=Path,required=True)
    parser.add_argument('--include-dir',type=Path,action='append',default=[])
    parser.add_argument('--unit',type=Path,action='append',default=[],
                        help='Additional Pascal source, repeated in mparm --unit order')
    parser.add_argument('--defines-file',type=Path,action='append',default=[],
                        help='Resolved additional PLD file, repeated in mparm order')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--routine',action='append',help='Repeat for each required public routine')
    group.add_argument('--all-public',action='store_true',help='Require every ordinary public routine')
    parser.add_argument('--expect-sha256',help='Require this prior source contract hash')
    parser.add_argument('--build-result',type=Path,help='Additionally check mparm inputs, BIN and listed call paths')
    args = parser.parse_args()
    try:
        report = audit(args.project,args.exclude_unit,args.replacement,args.routine,search=args.include_dir,units=args.unit,
                       defines_files=args.defines_file,expected=args.expect_sha256,result=args.build_result)
    except (OSError,ValueError) as exc:
        parser.exit(1,str(exc)+'\n')
    print(json.dumps(report,indent=2))


if __name__ == '__main__':
    main()
