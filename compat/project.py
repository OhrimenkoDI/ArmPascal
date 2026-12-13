"""Read-only .mppar import and byte-identical snapshots; never run legacy builds."""
from pathlib import Path
import configparser
import hashlib
import json
from .frontend import tokenize, findings, CompatibilityError


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_source(path):
    data = Path(path).read_bytes()
    # Legacy sources use CP1251. Do not silently guess UTF-8 for unmarked files.
    encoding = 'utf-8-sig' if data.startswith(b'\xef\xbb\xbf') else 'cp1251'
    return data.decode(encoding), encoding


def read_project(project):
    path = Path(project).resolve()
    text, encoding = read_source(path)
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(text)
    def values(section, prefix):
        if not parser.has_section(section): return []
        items = [(int(k[len(prefix):]), v) for k, v in parser[section].items()
                 if k.startswith(prefix) and k[len(prefix):].isdigit()]
        return [v for _, v in sorted(items)]
    return {'project': path.name, 'root': path.parent, 'encoding': encoding,
            'target': parser.get('DEVICE', 'Name'),
            'clockHz': parser.getint('DEVICE', 'Clock'),
            'files': values('FILES', 'file'), 'paths': values('SEARCH_PATH', 'path'),
            'definesFiles': values('PLDS', 'file'), 'libraries': values('Useses', 'file')}


def resolved_exclusions(project):
    """Match the first existing file, using the same precedence as build_inputs."""
    search = [Path(project['path']).parent, *map(Path, project['searchPaths'])]
    excluded = []
    for name in project['excludedUnits']:
        for directory in search:
            candidate = (directory / name.replace('\\', '/')).resolve()
            if candidate.is_file():
                excluded.append((name, candidate))
                break
    return excluded


def check_excluded_sources(project, sources):
    """Reject file aliases, but allow a different unit with the same basename."""
    for name, old in resolved_exclusions(project):
        for path in sources:
            if path.samefile(old):
                raise ValueError(f"PROJ001: {project['path']}: {path} reintroduces "
                                 f"excluded unit {name} resolved to {old}")


def project_entry_key(name):
    """Match manifest spellings without folding distinct names such as sharp s and ss."""
    return Path(name.replace('\\', '/')).as_posix().lower()


def build_inputs(project, exclude_units=(), include_dirs=()):
    project = Path(project).resolve()
    before = project.read_bytes()
    try:
        cfg = read_project(project)
    except (configparser.Error, ValueError) as exc:
        raise ValueError(f'PROJ001: {project}: {exc}') from exc
    if project.read_bytes() != before:
        raise ValueError(f'PROJ001: {project}: project changed while reading the manifest')
    if not cfg['files']:
        raise ValueError(f'PROJ001: {project}: [FILES] does not list a main program')

    def relative(name):
        return Path(name.replace('\\', '/'))

    units = [project_entry_key(name) for name in cfg['files'][1:]]
    excluded = set()
    for name in exclude_units:
        key = project_entry_key(name)
        if key in excluded:
            raise ValueError(f'PROJ001: {project}: duplicate --exclude-unit selection')
        excluded.add(key)
        if key not in units:
            raise ValueError(f'PROJ001: {project}: --exclude-unit must match a listed unit: {name}')

    root = project.parent
    configured = [(root/relative(name)).resolve() for name in cfg['paths']]
    active = [path for path in configured if path.is_dir()]
    search = list(dict.fromkeys([*(Path(p).resolve() for p in include_dirs), *active]))

    def locate(name, extensions):
        path = relative(name)
        if path.suffix.casefold() not in extensions:
            raise ValueError(f'PROJ001: {project}: unsupported project input: {name}')
        for directory in [root, *search]:
            candidate = (directory/path).resolve()
            if candidate.is_file():
                return candidate
        raise ValueError(f'PROJ001: {project}: project input not found: {name}')

    names = [cfg['files'][0], *(name for name, key in zip(cfg['files'][1:], units) if key not in excluded)]
    inputs = [locate(name, {'.mpas', '.pas'}) for name in names]
    flags = [locate(name, {'.pld'}) for name in cfg['definesFiles']]
    meta = {'path': str(project), 'sha256': sha256(before), 'device': cfg['target'], 'clockHz': cfg['clockHz'],
            'sources': [str(path) for path in inputs], 'excludedUnits': [name for name, key in zip(cfg['files'][1:], units)
                                                                      if key in excluded],
            'legacyLibraries': cfg['libraries'], 'searchPaths': [str(path) for path in search],
            'missingSearchPaths': [str(path) for path in configured if path not in active]}
    if excluded:
        check_excluded_sources(meta, inputs)
    return inputs, flags, search, meta


def inspect_project(project, snapshot):
    path = Path(project).resolve()
    cfg = read_project(path)
    root = cfg.pop('root')
    snapshot = Path(snapshot).resolve()
    if snapshot == root or snapshot.is_relative_to(root) or root.is_relative_to(snapshot):
        raise ValueError('Snapshot and legacy project must be separate trees')
    if snapshot.exists(): raise ValueError('Snapshot already exists; choose a fresh destination')
    candidates = {path}
    missing, external = [], []
    for name in cfg['files'] + cfg['definesFiles']:
        candidate = (root / name.replace('\\', '/')).resolve()
        if not candidate.is_relative_to(root): external.append(name)
        elif not candidate.is_file(): missing.append(name)
        else: candidates.add(candidate)
    for name in ['.', *cfg['paths']]:
        directory = (root / name.replace('\\', '/')).resolve()
        if directory.is_relative_to(root) and directory.is_dir():
            for candidate in directory.glob('*.mpas'):
                candidate = candidate.resolve()
                if candidate.is_relative_to(root): candidates.add(candidate)
    report = {**cfg, 'snapshot': str(snapshot), 'missing': missing,
              'externalPathsNotCopied': external, 'files': [],
              'note': 'Lexical inventory, not a proof of complete project compatibility.'}
    for source in sorted(candidates):
        relative = source.relative_to(root).as_posix()
        before = source.read_bytes()
        dest = snapshot / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(before)
        if source.read_bytes() != before or dest.read_bytes() != before:
            raise RuntimeError(f'Source changed during read/copy: {source}')
        entry = {'path': relative, 'sha256': sha256(before), 'bytes': len(before)}
        if source.suffix.lower() == '.mpas':
            text, encoding = read_source(dest)
            entry['encoding'] = encoding
            try:
                tokens = tokenize(text, relative)
                entry['issueCounts'], entry['issues'] = {}, []
                for token, code, _ in findings(tokens):
                    count = entry['issueCounts'].get(code, 0) + 1
                    entry['issueCounts'][code] = count
                    # Preserve counts, sample locations; do not copy private string contents.
                    if count <= 3:
                        entry['issues'].append({'code': code, 'line': token.line,
                            'column': token.column,
                            'feature': token.kind if token.kind in ('literal', 'directive') else token.text})
                entry['sampleLimitPerCode'] = 3
                entry['integerByteCalls'] = sum(t.kind == 'id' and t.text.lower() in
                                                ('lo', 'hi', 'higher', 'highest') for t in tokens)
            except CompatibilityError as exc:
                entry['issueCounts'] = {exc.code: 1}
                entry['issues'] = [{'code': exc.code, 'line': exc.line,
                                    'column': exc.column, 'feature': str(exc)}]
        report['files'].append(entry)
    report['sourceFiles'] = sum(f['path'].lower().endswith('.mpas') for f in report['files'])
    counts = {}
    for entry in report['files']:
        for code, count in entry.get('issueCounts', {}).items(): counts[code] = counts.get(code, 0)+count
    report['featureOccurrences'] = counts
    (snapshot/'snapshot-manifest.json').write_text(json.dumps(report, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    return report
