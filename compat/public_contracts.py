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
from .mparm import _program_calls
from .preprocessor import flags_from_pld, preprocess
from .project import build_inputs, read_source, resolved_exclusions, sha256
from .project_scope import SourceScope
from .targets import get_target


def _check(condition, detail):
    if not condition:
        raise ValueError(f'MPARM006: Public routine audit: {detail}')


def _select(project, excluded, provider, search):
    sources, plds, _, meta = build_inputs(project, [excluded], search)
    matches = resolved_exclusions(meta)
    _check(len(matches) == 1, f'expected one existing excluded unit: {excluded}')
    _, old = matches[0]
    _check(old.suffix.lower() in ('.mpas', '.pas'), f'expected a Pascal declaration unit: {old}')
    _check(provider.suffix.lower() == '.mpas' and provider.is_file(), f'expected a Pascal provider: {provider}')
    paths = [*sources, old, provider]
    for i, path in enumerate(paths):
        _check(not any(path.samefile(other) for other in paths[:i]), f'duplicate source: {path}')
    return sources, plds, meta, old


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


def _linked(marker, report, project, scopes, provider, receipt, read):
    """Match mparm inputs and require a unique reachable symbol for every selected name."""
    raw = read(marker)
    data = json.loads(raw)
    _check(data['status'] == 'passed' and data['target'] == report['target'], 'unexpected build status or CPU')
    recorded = data['legacyProject']
    _check(all(recorded[key] == value for key, value in project.items()), 'different project or source selection')
    _check(recorded['additionalSources'] == [str(provider)], 'expected a single additional Pascal provider')
    driver = data['mparmInvocation']
    _check(driver['projectSha256'] == project['sha256'], 'project hash mismatch')
    _check(data['preprocessing']['flags'] == report['flags'], 'preprocessor flags differ')
    rules = driver['vendorUnits']
    _check(len(rules) == 1 and 'externalContract' not in rules[0], 'expected one whole-unit replacement')
    rule = rules[0]
    _check(rule['source'] == str(provider) and rule['sha256'] == receipt[provider] and
           rule['unit'].lower() == report['unit'].lower(), 'different replacement')
    resolved = driver['resolvedInputs']
    _check(not resolved['includes'], 'active INCLUDE is unsupported')
    for key, paths in (('sources', [*project['sources'],str(provider)]), ('definesFiles', report['definesFiles'])):
        expected = [(name,receipt[Path(name)]) for name in paths]
        _check([(row['path'],row['sha256']) for row in resolved[key]] == expected, f'{key} changed since build')

    # Source fixes in an unrelated caller are recorded, not certified. Never
    # infer an unchanged API if the provider or an imported unit was rewritten.
    needed = {scopes[-1].name.lower()}
    pending = list(scopes[-1].imports)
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
    paths = {}
    for entry in report['matchedRoutines']:
        prefix = report['unit'].upper() + '_$$_' + entry['name'].upper()
        candidates = [s for s in parents if s.upper() == prefix or s.upper().startswith(prefix+'$')]
        _check(len(candidates) == 1, f"expected one reachable call target for {entry['name']}")
        chain = [candidates[0]]
        while parents[chain[-1]] is not None:
            chain.append(parents[chain[-1]])
        paths[entry['name']] = chain[::-1]
    return dict(markerSha256=sha256(raw), elfSha256=sha256(snapshot), imageSha256=data['sha256'], profile=data['profile'],
                disassemblySha256=sha256(assembly), library=rule['library'], callPaths=paths,
                sourceFixes=data['sourceFixes'])


def audit(project, excluded, replacement, names=None, *, search=(), expected=None, result=None):
    """Compare a named API, or all ordinary public routines when names is None."""
    provider = Path(replacement).resolve()
    selected = _select(project, excluded, provider, search)
    sources, plds, meta, old = selected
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
    if own.name.lower() != provider.stem.lower():
        own.fail(1, 'Public routine provider name differs from filename')
    dependencies = [scope(path) for path in sources[1:]]
    program = scope(sources[0], 'program')
    declared = [e.token.text for e in original.exports(inspect_external=True)
                if e.kind == 'routine' and not e.external]
    requested = declared if names is None else list(names)
    matched = compare_routines(original,own,requested,dependencies)
    checked = {r['name'].lower() for r in matched}
    report = dict(mode='ordinary-public-routines', unit=original.name, target=target, flags=sorted(flags),
                  declaration=str(old), replacement=str(provider), project=meta['path'], definesFiles=list(map(str,plds)),
                  inputs=[dict(path=str(p),sha256=h) for p,h in receipt.items()],
                  matchedRoutines=matched, omittedRoutines=[n for n in declared if n.lower() not in checked],
                  excludedExternal=[row['name'] for row in inventory(original)], checkedExternal=False,
                  checkedImplementation=False, checkedBinaryABI=False)
    digest = sha256(json.dumps(report,sort_keys=True,separators=(',',':')).encode())
    report['contractSha256'] = digest
    if expected is not None:
        _check(re.fullmatch('[a-fA-F0-9]{64}',expected) and expected.lower()==digest, 'contract hash mismatch')
    if result is not None:
        _check(expected is not None, '--build-result requires the preflight --expect-sha256')
        try:
            report['linked'] = _linked(Path(result).resolve(),report,meta,[program,*dependencies,own],
                                       provider,receipt,read)
        except (KeyError,IndexError,TypeError,AttributeError,json.JSONDecodeError) as exc:
            raise ValueError(f'MPARM006: Invalid mparm result: {exc}') from exc
    _check(_select(project, excluded, provider, search)==selected, 'source selection changed during audit')
    for path, digest in receipt.items():
        _check(sha256(path.read_bytes())==digest,f'input changed during audit: {path}')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('project',type=Path)
    parser.add_argument('--exclude-unit',required=True)
    parser.add_argument('--replacement',type=Path,required=True)
    parser.add_argument('--include-dir',type=Path,action='append',default=[])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--routine',action='append',help='Repeat for each required public routine')
    group.add_argument('--all-public',action='store_true',help='Require every ordinary public routine')
    parser.add_argument('--expect-sha256',help='Require this prior source contract hash')
    parser.add_argument('--build-result',type=Path,help='Additionally check mparm inputs, BIN and listed call paths')
    args = parser.parse_args()
    try:
        report = audit(args.project,args.exclude_unit,args.replacement,args.routine,search=args.include_dir,
                       expected=args.expect_sha256,result=args.build_result)
    except (OSError,ValueError) as exc:
        parser.exit(1,str(exc)+'\n')
    print(json.dumps(report,indent=2))


if __name__ == '__main__':
    main()
