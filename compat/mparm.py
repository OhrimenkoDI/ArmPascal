"""Translate the supported arguments of a mikroPascal ARM project build."""

from dataclasses import dataclass
from decimal import Decimal
from configparser import Error as ProjectSyntaxError
import json
from pathlib import Path
import re

from .project import build_inputs, project_entry_key, read_project, resolved_exclusions, sha256


STRUCTURAL = {'-MSF', '-DBG', '-LHF', '-BIN', '-RA'}
VENDOR_FLAGS = {'-Y', '-DL', '-SSA', '-O11111114'}
VENDOR_LIBRARIES = {
    '__lib_math.emcl', '__lib_mathdouble.emcl', '__lib_delays.emcl', '__lib_system_4xx.emcl',
    '__lib_gpio_32f401x_defs.emcl', '__lib_gpio_32f4x1.emcl', '__lib_string.emcl',
    '__lib_conversions.emcl', '__lib_trigon.emcl', '__lib_button.emcl',
    '__lib_i2c_32f4x1_123.emcl', '__lib_uart_126.emcl',
}
VALUES = ('-FO', '-SP', '-N', '-P')


def check_positional_paths(checks, listed):
    """Explicit Pascal paths must match the actual selection, including under the build lock."""
    for row in checks:
        if not 0 <= row['index'] < len(listed):
            raise ValueError('MPARM001: Project source list changed before path validation')
        selected = listed[row['index']]
        if Path(row['path']) != selected:
            raise ValueError(f"MPARM001: Positional Pascal path {row['path']} does not match "
                             f"the selected project source {selected}")


def check_unit_sources(mappings, project, listed, *, diagnostic='MPARM001'):
    """Check physical aliases of the active project inputs and exclusions."""
    excluded = resolved_exclusions(project)

    for row in mappings:
        path = Path(row['source'])
        label = f"{diagnostic}: Replacement for {row['library']} ({path})"
        if path.samefile(listed[0]):
            raise ValueError(f'{label} is the main program {listed[0]}')
        for name, old in excluded:
            if path.samefile(old):
                raise ValueError(f'{label} reintroduces excluded unit {name} resolved to {old}')
        for other in listed:
            if path != other and path.stem.casefold() == other.stem.casefold():
                raise ValueError(f'{label} conflicts with retained project source {other}')


def _same_unit(stem, declared):
    # The Pascal lexer accepts ASCII identifiers. Unicode uppercasing can expand
    # a different filename into that same identifier (e.g. sharp s into SS).
    return stem.isascii() and declared.isascii() and stem.lower() == declared.lower()


def check_unit_declarations(mappings, inputs, sources):
    """Diagnose the active Pascal header before generating or linking a different unit."""
    from .frontend import CompatibilityError
    from .project_scope import SourceScope
    for row in mappings:
        path = Path(row['source'])
        scope = SourceScope(sources[inputs.index(path)], path, 'unit')
        if not _same_unit(row['unit'], scope.name):
            label = f"Pascal replacement for {row['library']}" if 'library' in row else '--unit'
            raise CompatibilityError(path, scope.tokens[1], 'MPARM001',
                                     f"{label}: declared unit "
                                     f"{scope.name} does not match filename stem {row['unit']}")


def _check_extra_units(units, replacements, project, listed):
    """Reject physical aliases and unit-name collisions, including newly selected files."""
    active = [*listed, *(Path(row['source']) for row in replacements)]
    excluded = resolved_exclusions(project)
    for row in units:
        path = Path(row['source'])
        for name, old in excluded:
            if path.samefile(old):
                raise ValueError(f'--unit {path} reintroduces excluded unit {name}')
        for other in active:
            if path.stem.casefold() == other.stem.casefold() or path.samefile(other):
                raise ValueError(f'--unit {path} conflicts with {other}')
        active.append(path)


def _select_extra_pld(root, search, operand):
    """Only the project root and explicit -SP paths apply to additional PLDs."""
    for directory in (root, *search):
        candidate = directory / operand
        if candidate.is_file():
            return candidate.resolve()
    return None


@dataclass(frozen=True)
class ProjectSelection:
    """Preserve the CLI search order separately from active manifest directories."""
    cli_search: tuple[Path, ...]
    project_flags: tuple[Path, ...]
    extra_plds: tuple[tuple[Path, Path], ...] = ()

    def verify(self, project, *, replacements=(), units=()):
        # Reuse the driver's resolver. A previously missing directory may now
        # exist, so passing the old merged search list would give it the wrong rank.
        try:
            sources, flags, search, current = build_inputs(
                Path(project['path']), project['excludedUnits'], self.cli_search)
        except (OSError, ValueError) as exc:
            raise ValueError(f"MPARM006: Cannot reselect inputs of {project['path']}: {exc}") from exc
        if current['sha256'] != project['sha256']:
            raise ValueError(f"MPARM006: Project changed during input selection: {project['path']}")
        for kind, original, selected in (
                ('source', map(Path, project['sources']), sources),
                ('PLD', self.project_flags, flags)):
            for before, after in zip(original, selected, strict=True):
                if before != after:
                    raise ValueError(f'MPARM006: Project {kind} selection changed: {before} -> {after}')
        # Re-evaluate the original operands, not the normalized replay paths.
        for operand, before in self.extra_plds:
            try:
                after = _select_extra_pld(Path(project['path']).parent, self.cli_search, operand)
            except (OSError, ValueError) as exc:
                raise ValueError(f'MPARM006: Cannot reselect additional PLD {before}: {exc}') from exc
            if after is None:
                raise ValueError(f'MPARM006: Additional PLD no longer found: {before}')
            if after != before:
                raise ValueError(f'MPARM006: Additional PLD selection changed: {before} -> {after}')
        if units:
            try:
                _check_extra_units(units, replacements, current, sources)
            except (OSError, ValueError) as exc:
                raise ValueError(f'MPARM006: Cannot recheck additional units: {exc}') from exc
        if replacements and current['excludedUnits']:
            # build_inputs checks retained files, but an additional replacement
            # can now alias a newly selected exclusion without changing its bytes.
            try:
                check_unit_sources(replacements, current, sources, diagnostic='MPARM006')
                for row in replacements:
                    contract = row.get('externalContract') or row.get('publicContract')
                    if contract and (contract['excludedUnit'], Path(contract['path'])) not in resolved_exclusions(current):
                        raise ValueError(f"MPARM006: EXTERNAL declaration selection changed: {contract['path']}")
            except OSError as exc:
                raise ValueError(f"MPARM006: Cannot recheck replacements of {current['path']}: {exc}") from exc
        return search


def verify_resolved_inputs(metadata, project, selection=None):
    """Check selected bytes and return the current project search order, if any."""
    resolved = metadata['resolvedInputs']
    sources = {Path(row['path']): row['sha256'] for row in resolved['sources']}
    for rule in metadata.get('vendorUnits', ()):
        if sources.get(Path(rule['source'])) != rule['sha256']:
            raise ValueError(f"MPARM006: Input differs from --emcl-unit validation for "
                             f"{rule['library']}: {rule['source']}")
    for unit in metadata.get('extraUnits', ()):
        if sources.get(Path(unit['source'])) != unit['sha256']:
            raise ValueError(f"MPARM006: Input differs from --unit validation: {unit['source']}")
    rows = [*resolved['sources'], *resolved['definesFiles']]
    rows.extend(unit['externalContract'] for unit in metadata.get('vendorUnits', ()) if 'externalContract' in unit)
    rows.extend(unit['publicContract'] for unit in metadata.get('vendorUnits', ()) if 'publicContract' in unit)
    if project is not None:
        rows.append(project)
    _verify_files(rows)
    if selection is not None:
        # A new higher-priority file between CLI parsing and the project lock
        # must not silently combine both versions of the same declaration.
        for check in metadata.get('definesPathChecks', ()):
            selected = selection.project_flags[check['index']]
            if selected != Path(check['path']):
                raise ValueError(f"MPARM006: Positional project PLD selection changed: "
                                 f"{check['path']} -> {selected}")
        return selection.verify(project, replacements=metadata.get('vendorUnits', ()),
                                units=metadata.get('extraUnits', ()))


def _verify_files(rows):
    for row in rows:
        path = Path(row['path'])
        try:
            actual = sha256(path.read_bytes())
        except OSError as exc:
            raise ValueError(f'MPARM006: Cannot verify selected input {path}: {exc}') from exc
        if actual != row['sha256']:
            raise ValueError(f'MPARM006: Selected input changed during build: {path}')


class ActiveIncludes:
    """Record each active read in expansion order. Keep the lookup operands private."""

    def __init__(self, resolver, read_input, metadata):
        self.resolver = resolver
        self.read_input = read_input
        self.names = []
        self.rows = []
        self.locations = []
        metadata['resolvedInputs']['includes'] = self.rows

    def __call__(self, current, name):
        path = self.resolver.resolve_path(current, name)
        text = self.read_input(path, self.rows)
        self.rows[-1]['includedFrom'] = current
        self.names.append(name)
        self.locations.append(current)
        return str(path), text

    def bind_locations(self, prepared):
        """Use the preprocessor's expansion order, including repeated directives."""
        directives = (item for _, info in prepared for item in info['includes'])
        for index, (row, directive) in enumerate(zip(self.rows, directives, strict=True)):
            if (row['path'], row['includedFrom']) != (directive['path'], directive['includedFrom']):
                raise ValueError(f"MPARM006: Include trace mismatch for {row['path']}")
            self.locations[index] = f"{row['includedFrom']}({directive['line']})"

    def verify(self, *, source_roots=(), search=None):
        resolver = self.resolver
        if self.rows and search is not None:
            # A missing [SEARCH_PATH] directory may have appeared since expansion.
            # Rebuild both the search order and the list of allowed roots together.
            from .includes import IncludeResolver
            try:
                resolver = IncludeResolver(source_roots, search)
            except (OSError, ValueError) as exc:
                raise ValueError(f'MPARM006: Cannot recheck include roots: {exc}') from exc
        unique = {}
        for name, row, location in zip(self.names, self.rows, self.locations, strict=True):
            path = Path(row['path'])
            parent = row['includedFrom']
            try:
                selected = resolver.resolve_path(parent, name)
            except (OSError, ValueError) as exc:
                raise ValueError(f'MPARM006: Cannot resolve include {path} from {location}: {exc}') from exc
            if selected != path:
                raise ValueError(f'MPARM006: Include selection changed in {location}: {path} -> {selected}')
            if unique.setdefault(path, row)['sha256'] != row['sha256']:
                raise ValueError(f'MPARM006: Include changed between reads: {path} at {location}')
        _verify_files(unique.values())


def _program_calls(translated, disassembly):
    """Trace direct BL/BLX edges with matching objdump entry addresses.

    Preserve direct calls from program routines. A transitive proof additionally
    needs a chain from the program entry through translated Pascal sources only.
    """
    from collections import deque
    program = 'P$' + translated[0][2]['unit'].upper() + '_$$_'
    units = {info['unit'].upper() for _, _, info in translated[1:] if info['kind'] == 'unit'}
    entries = {}
    edges = {}
    caller = None
    for line in disassembly.splitlines():
        label = re.match(r'^([0-9a-f]+) <([^>]+)>:', line)
        if label:
            caller = label[2]
            # Multiple addresses for a name cannot identify one destination.
            entries[caller] = int(label[1], 16) if caller not in entries else None
        elif caller:
            call = re.match(r'^\s*[0-9a-f]+:\s+(?:[0-9a-f]{4}\s+){1,2}'
                            r'blx?\s+([0-9a-f]+)\s+<([^>+]+)>', line)
            if call:
                edges.setdefault(caller, []).append((call[2], int(call[1], 16)))

    starts = [name for name, addr in entries.items() if addr is not None
              and name.upper() in ('MAIN', 'PASCALMAIN')]
    direct = set()
    for name, calls in edges.items():
        if name in starts or (name.upper().startswith(program) and entries[name] is not None):
            direct.update(symbol for symbol, address in calls if entries.get(symbol) == address)

    parents = dict.fromkeys(starts)
    queue = deque(starts)
    while queue:
        caller = queue.popleft()
        for symbol, address in edges.get(caller, ()):
            if symbol in parents or entries.get(symbol) != address:
                continue
            owner, separator, _ = symbol.upper().partition('_$$_')
            if not (symbol.upper().startswith(program) or (separator and owner in units)):
                continue
            parents[symbol] = caller
            queue.append(symbol)
    return direct, parents


def verify_unit_links(mappings, inputs, translated, disassembly):
    """Require direct program calls or verifiable call chains into each requested Pascal unit."""
    calls, parents = _program_calls(translated, disassembly)
    for mapping in mappings:
        path = Path(mapping['source'])
        generated, code, info = translated[inputs.index(path)]
        unit = mapping['unit'].upper()
        if (info['kind'] != 'unit' or not _same_unit(mapping['unit'], info['unit'])
                or generated.read_bytes() != code.encode('utf-8')
                or sha256(path.read_bytes()) != mapping['sha256']):
            raise ValueError(f'MPARM001: Pascal replacement source mismatch: {path}')
        targets = sorted(name for name in calls if name.upper().startswith(unit + '_$$_'))
        mapping.pop('linkedCallPaths', None)
        if not targets:
            # Report only external entries to this unit, not its private helper calls.
            prefix = unit + '_$$_'
            targets = sorted(name for name, parent in parents.items()
                             if parent and name.upper().startswith(prefix) and not parent.upper().startswith(prefix))
            if not targets:
                raise ValueError(f"MPARM001: No direct program call or source-unit call chain to "
                                 f"Pascal replacement for {mapping['library']}: {path}")
            paths = []
            for name in targets:
                chain = [name]
                while parents[chain[-1]] is not None:
                    chain.append(parents[chain[-1]])
                paths.append(chain[::-1])
            mapping['linkedCallPaths'] = paths
        mapping['linkedCalls'] = targets


def _library_key(name):
    """Compare lowercase filenames without folding sharp s into two separate letters."""
    return name.lower()


def attach_contracts(metadata, specs, project, exclude_units, search, output, *, public=False):
    """Bind each explicit request to one vendor rule and one manifest exclusion."""
    field = 'publicContract' if public else 'externalContract'
    option = 'public routine audit' if public else '--external-contract'
    mappings = {_library_key(u['library']): u for u in metadata.get('vendorUnits', ())}
    try:
        _, _, _, report = build_inputs(project, exclude_units, search)
        if report['sha256'] != metadata['projectSha256']:
            raise ValueError('project changed while resolving declarations')
        excluded = resolved_exclusions(report)
        selected = {}
        for spec in specs:
            library, sep, requested = spec.partition('=')
            if not sep or Path(requested).suffix.lower() not in ('.mpas', '.pas'):
                raise ValueError('expected NAME.emcl=EXCLUDED.mpas')
            rule = mappings.get(_library_key(library))
            if rule is None or field in rule:
                raise ValueError(f'expected one matching --emcl-unit for {library}')
            matches = [(name, path) for name, path in excluded
                       if project_entry_key(name) == project_entry_key(requested)]
            if len(matches) != 1:
                raise ValueError(f'expected one existing --exclude-unit for {requested}')
            name, path = matches[0]
            if path.is_relative_to(output) or path.suffix.lower() not in ('.mpas', '.pas'):
                raise ValueError(f'expected Pascal source outside output directory: {path}')
            if any(path.samefile(other) for other in selected.values()) or path.samefile(rule['source']):
                raise ValueError(f'non-unique EXTERNAL declaration source: {path}')
            selected[project_entry_key(name)] = path
            rule[field] = dict(excludedUnit=name, path=str(path), sha256=sha256(path.read_bytes()))
        return selected
    except (OSError, ValueError) as exc:
        raise ValueError(f'MPARM001: {option}: {exc}') from exc


def option_value(option, value):
    """At the argv boundary accept an unquoted value or one literal enclosing pair."""
    if '"' in value:
        if value.count('"') != 2 or not (value.startswith('"') and value.endswith('"')):
            raise ValueError(f'MPARM001: Malformed quotes in value for {option}')
        value = value[1:-1]
    if not value:
        raise ValueError(f'MPARM001: Missing value for {option}')
    return value


def _project_pld_bindings(metadata):
    # Replayed operands are absolute. Keep the association with the manifest
    # so a new search result cannot turn the old file into an extra set of flags.
    return [f"{row['index']}={row['path']}" for row in metadata.get('definesPathChecks', ())]


def parse_mparm(argv, *, fpc_settings=False, exclude_units=(), emcl_units=(), extra_plds=None,
                external_contracts=(), output=None, units=(), public_routines=(),
                all_public=False, public_sha256=None, expected_plds=()):
    values, search, flags, vendor_flags, libraries, sources, plds = {}, [], [], [], [], [], []

    omitted = []

    def fail(message):
        raise ValueError(f'MPARM001: {message}')

    mappings = {}
    if emcl_units and not fpc_settings:
        fail('--emcl-unit requires --fpc-settings')
    for spec in emcl_units:
        library, sep, filename = spec.partition('=')
        key = _library_key(library)
        if not sep or not re.fullmatch(r'[\w.-]+\.emcl', key) or Path(filename).suffix.lower() != '.mpas':
            fail('Expected --emcl-unit NAME.emcl=PATH.mpas')
        if key in VENDOR_LIBRARIES or key in mappings:
            fail(f'Duplicate or built-in migration rule for {library}')
        path = Path(filename).resolve()
        if path.suffix.lower() != '.mpas' or not path.is_file():
            fail(f'Pascal replacement not found: {filename}')
        for other, row in mappings.items():
            if row['unit'].casefold() == path.stem.casefold() or path.samefile(row['source']):
                fail(f"Duplicate Pascal replacement unit: {other}={row['source']} and {key}={path}")
        try:
            digest = sha256(path.read_bytes())
        except OSError as exc:
            fail(f'Cannot read Pascal replacement {path}: {exc}')
        mappings[key] = {'unit': path.stem, 'source': str(path), 'sha256': digest}

    # Record validated operands in encounter order, including repeated flags and paths.
    # Do not log the raw command line or the caller's environment.
    ordered = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        index += 1
        upper = arg.upper()
        if upper in STRUCTURAL:
            flags.append(upper)
            ordered.append(upper)
        elif upper == '-UICD':
            if not fpc_settings:
                fail('-UICD requires --fpc-settings to omit MikroE hardware debugger mode')
            ordered.append(upper)
            if upper not in omitted:
                omitted.append(upper)
        elif upper in VENDOR_FLAGS:
            vendor_flags.append(upper)
            ordered.append(upper)
        elif upper.startswith('-PF'):
            fail('Use -N with a .mppar path')
        elif upper.startswith(VALUES):
            option = next(option for option in VALUES if upper.startswith(option))
            value = arg[len(option):]
            if not value:
                if index == len(argv) or argv[index].startswith('-'):
                    fail(f'Missing value for {option}')
                value = argv[index]
                index += 1
            value = option_value(option, value)
            if option == '-SP':
                search.append(Path(value).resolve())
                ordered.extend([option, str(search[-1])])
            else:
                if option in values:
                    fail(f'Duplicate option {option}')
                values[option] = value
                ordered.extend([option, value])
                if option == '-N':
                    project_index = len(ordered) - 1
        else:
            suffix = Path(arg.replace('\\', '/')).suffix.casefold()
            if arg.startswith('-'):
                fail(f'Unsupported option {arg}')
            if suffix in ('.mpas', '.pas'):
                sources.append(arg)
                ordered.append(arg)
            elif suffix == '.pld':
                plds.append((len(ordered), arg))
                ordered.append(arg)
            elif suffix == '.emcl':
                basename = Path(arg.replace('\\', '/')).name
                key = _library_key(basename)
                if key in mappings:
                    if basename != arg or 'library' in mappings[key]:
                        fail(f'Expected exactly one bare library name for {key}')
                    mappings[key]['library'] = arg
                elif key in VENDOR_LIBRARIES:
                    libraries.append(arg)
                else:
                    fail(f'No project migration rule for vendor library {arg}')
                ordered.append(basename)
            else:
                fail(f'Unsupported input {arg}')

    for key, mapping in mappings.items():
        if 'library' not in mapping:
            fail(f'Unused --emcl-unit mapping for {key}')
    if '-N' not in values or Path(values['-N']).suffix.casefold() != '.mppar':
        fail('Expected -N with a .mppar project path')
    if (vendor_flags or libraries) and not fpc_settings:
        detail = ', '.join(vendor_flags + libraries)
        fail(f'Options and libraries specific to mPARM require --fpc-settings: {detail}')
    project = Path(values['-N']).resolve()
    ordered[project_index] = str(project)
    try:
        before = project.read_bytes()
        cfg = read_project(project)
        changed = project.read_bytes() != before
    except OSError as exc:
        fail(f'Cannot read -N project {project}: {exc.strerror or exc}')
    except (ProjectSyntaxError, ValueError) as exc:
        fail(f'{project}: {exc}')
    if changed:
        fail('The .mppar changed while reading the command')
    if '-P' in values and values['-P'].upper() != cfg['target'].upper():
        fail(f"-P {values['-P']} differs from the project device {cfg['target']}")

    oscillator_hz = None
    if '-FO' in values:
        mhz = values['-FO']
        if not re.fullmatch(r'\d{1,4}(?:\.\d{1,6})?', mhz):
            fail(f'Invalid MHz value for -FO: {mhz}')
        oscillator_hz = int(Decimal(mhz) * 1_000_000)
        if oscillator_hz <= 0 or oscillator_hz != cfg['clockHz']:
            fail(f"-FO {mhz} MHz differs from the project clock {cfg['clockHz']} Hz")

    def canonical(name):
        return (project.parent / name.replace('\\', '/')).resolve().as_posix().lower()

    metadata = {'projectSha256': sha256(before)}
    if mappings:
        metadata['vendorUnits'] = list(mappings.values())
    contract_paths = {}
    if public_routines or all_public or public_sha256 is not None:
        if bool(public_routines) == bool(all_public):
            fail('select either --public-routine NAME (repeatable) or --all-public')
        if external_contracts:
            fail('public routine audit and --external-contract are distinct checks; select one')
        if len(mappings) != 1 or len(exclude_units) != 1 or output is None:
            fail('public routine audit requires one --exclude-unit and one --emcl-unit')
        if public_sha256 is not None and not re.fullmatch('[a-fA-F0-9]{64}',public_sha256):
            fail('--public-sha256 requires a 64-digit hexadecimal SHA-256')
        rule = metadata['vendorUnits'][0]
        spec = rule['library']+'='+exclude_units[0]
        contract_paths = attach_contracts(metadata,[spec],project,exclude_units,search,Path(output).resolve(),
                                          public=True)
        rule['publicContract'].update(routines=None if all_public else list(public_routines),
                                      expectedSha256=public_sha256)
    if external_contracts:
        if output is None:
            fail('--external-contract requires an output directory')
        # An excluded declaration becomes an input when a contract is requested.
        # Bind it before checking positional paths so -SP and [SEARCH_PATH] apply.
        contract_paths = attach_contracts(metadata, external_contracts, project, exclude_units,
                                          search, Path(output).resolve())

    excluded = {canonical(name) for name in exclude_units}
    path_checks = []
    if sources:
        # Match exclusions by declared names, as build_inputs does, not by symlink targets.
        ignored = {project_entry_key(name) for name in exclude_units}
        listed = cfg['files']
        retained = [name for name in listed if project_entry_key(name) not in ignored]
        expected = listed if len(sources) == len(listed) else retained
        order_error = 'Positional Pascal files must match the order of the project sources'
        if len(sources) != len(expected):
            fail(order_error)
        index = 0
        for operand, declared in zip(sources, expected):
            path = Path(operand.replace('\\', '/'))
            key = project_entry_key(declared)
            # A matching relative entry is a project name, resolved via -SP.
            # An absolute path or a different spelling must name the actual file.
            explicit = bool(path.anchor) or project_entry_key(operand) != key
            if key in ignored:
                if key in contract_paths:
                    if explicit and (project.parent / path).resolve() != contract_paths[key]:
                        fail(f'Positional Pascal path {operand} does not match the selected '
                             f'EXTERNAL declaration {contract_paths[key]}')
                elif canonical(operand) != canonical(declared):
                    fail(order_error)
                continue
            if explicit:
                if path.name.lower() != Path(declared.replace('\\', '/')).name.lower():
                    fail(order_error)
                path_checks.append({'index': index, 'path': str((project.parent / path).resolve())})
            index += 1
    declared = {}
    if units or path_checks or (plds and cfg['definesFiles']):
        label = 'additional units' if units else ('positional Pascal sources' if path_checks else 'project PLD inputs')
        try:
            selected, project_flags, _, report = build_inputs(project, exclude_units, search)
        except (OSError, ValueError) as exc:
            fail(f'Cannot resolve {label}: {exc}')
        if report['sha256'] != sha256(before):
            fail(f'The .mppar changed while checking {label}')
        check_positional_paths(path_checks, selected)
        if units:
            if output is None:
                fail('--unit requires an output directory')
            extra = []
            try:
                for operand in units:
                    path = Path(operand).resolve()
                    if (path.suffix.lower() not in ('.pas', '.mpas') or not path.is_file()
                            or path.is_relative_to(Path(output).resolve())):
                        raise ValueError(f'expected Pascal source outside output directory: {path}')
                    extra.append(dict(source=str(path), unit=path.stem, sha256=sha256(path.read_bytes())))
                _check_extra_units(extra, mappings.values(), report, selected)
            except (OSError, ValueError) as exc:
                fail(f'--unit: {exc}')
            metadata['extraUnits'] = extra
        # A repeated manifest entry must use exactly the project's lookup order,
        # including [SEARCH_PATH]. Independent CLI definitions remain additive.
        declared = {Path(name.replace('\\', '/')): path
                    for name, path in zip(cfg['definesFiles'], project_flags, strict=True)}
    flags_files = []
    for position, name in plds:
        operand = Path(name.replace('\\', '/'))
        selected = declared.get(operand)
        if selected is None:
            selected = _select_extra_pld(project.parent, search, operand)
            if selected is None:
                fail(f'PLD file not found: {name}')
            if extra_plds is not None:
                # The public invocation retains the resolved absolute path as before.
                extra_plds.append((operand, selected))
        flags_files.append(selected)
        ordered[position] = str(selected)
    metadata.update(deviceOption=values.get('-P'), clockOptionHz=oscillator_hz,
                    translatedFlags=flags, positionalSources=sources, vendorOptionsReplaced=vendor_flags,
                    vendorLibrariesReplaced=libraries, legacyArguments=ordered)
    if path_checks:
        metadata['sourcePathChecks'] = path_checks
    if declared and flags_files:
        # Keep the association on replay, when the PLD operand is absolute.
        checks = [{'index': i, 'path': str(path)} for i, path in enumerate(project_flags)
                  if path in flags_files]
        if checks:
            metadata['definesPathChecks'] = checks
    if expected_plds:
        current = _project_pld_bindings(metadata)
        if list(expected_plds) != current:
            selected = ', '.join(f'{index}={path}' for index, path in enumerate(project_flags)) if declared else ''
            selected = selected or '(no project PLD operands)'
            fail('Positional project PLDs differ from --expect-project-pld: '
                 f"expected {', '.join(expected_plds)}, project selection {selected}. "
                 'Re-run the original command.')
    if mappings:
        for mapping in mappings.values():
            if canonical(mapping['source']) in excluded:
                fail(f"Pascal replacement for {mapping['library']} cannot also be excluded: {mapping['source']}")
    if omitted:
        metadata['vendorOptionsOmitted'] = omitted
    return project, search, flags_files, metadata


def record_driver_options(metadata, options, profile):
    """Record effective, repeatable APC options separately from the legacy arguments."""
    # --output belongs to a particular run. A replay must choose its own location.
    driver = ['--fpu', options.fpu]
    if options.g030_eabi is not None:
        driver.extend(['--g030-eabi', *map(str, options.g030_eabi)])
    if options.profile is not None:
        driver.extend(['--profile', options.profile])
    if options.dtcm_layout is not None:
        driver.extend(['--dtcm-layout', options.dtcm_layout])
    for option, enabled in (('--fpc-settings', options.fpc_settings),
                            ('--optimize-size', options.optimize_size),
                            ('--legacy-fpscr', options.legacy_fpscr),
                            ('--goz-g2t-legacy-fpscr', options.goz_g2t_legacy_fpscr)):
        if enabled:
            driver.append(option)
    for option, values in (('--library', options.library), ('--fix', options.fix),
                           ('--exclude-unit', options.exclude_unit)):
        for value in values:
            driver.append(f'{option}={value}')
    driver.extend('--expect-project-pld='+binding for binding in _project_pld_bindings(metadata))
    for unit in metadata.get('extraUnits', ()):
        driver.append(f"--unit={unit['source']}")
    for unit in metadata.get('vendorUnits', ()):
        driver.append(f"--emcl-unit={unit['library']}={unit['source']}")
        if 'externalContract' in unit:
            driver.append(f"--external-contract={unit['library']}={unit['externalContract']['excludedUnit']}")
        if 'publicContract' in unit:
            contract = unit['publicContract']
            if contract['routines'] is None:
                driver.append('--all-public')
            else:
                driver.extend('--public-routine='+name for name in contract['routines'])
            if contract['expectedSha256'] is not None:
                driver.append('--public-sha256='+contract['expectedSha256'])
    source = '--profile' if options.profile is not None else (
        '-DBG' if '-DBG' in metadata['translatedFlags'] else 'default')
    arguments = [*driver, '--', *metadata.get('legacyArguments', ())]
    metadata.update(driverArguments=driver, effectiveProfile=profile, profileSource=source,
                    argumentsSha256=sha256(json.dumps(arguments, separators=(',', ':')).encode('ascii')))
