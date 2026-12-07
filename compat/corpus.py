"""Read/copy user projects once, then analyse only verified private snapshots."""
import configparser
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import stat

from .frontend import CompatibilityError, findings, tokenize, translate
from .project import read_project, read_source
from .strings import project_symbols
from .preprocessor import flags_from_pld, preprocess, public_info, remap_error
from .includes import IncludeResolver
from .device_flags import predefined_flags,KNOWN_PREDEFINED

EXTENSIONS = {'.mpas', '.mppar', '.pld', '.inc', '.pas', '.pp', '.s', '.ld',
              '.emcl', '.cfg', '.md', '.json', '.xml'}
SKIP_DIRS = {'.git', '.codex', '.agents', '__pycache__', 'node_modules', 'build', '.venv'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_snapshot(snapshot):
    snapshot = Path(snapshot).resolve()
    manifest = json.loads((snapshot/'corpus-manifest.json').read_text(encoding='utf-8'))
    for row in manifest['files']:
        path = (snapshot/row['path']).resolve()
        if not path.is_relative_to(snapshot) or sha(path) != row['sha256']:
            raise ValueError('Snapshot integrity failure: '+row['path'])
    return manifest


def snapshot_project(original, destination):
    original, destination = Path(original).resolve(), Path(destination).resolve()
    if original == destination or original.is_relative_to(destination) or destination.is_relative_to(original):
        raise ValueError('Original and snapshot must be separate trees')
    if not original.is_dir():
        raise ValueError('Project directory is missing: '+str(original))
    if destination.exists():
        manifest = verify_snapshot(destination)
        if manifest['original'] != str(original):
            raise ValueError('Snapshot belongs to another original')
        return manifest
    destination.mkdir(parents=True)
    manifest = {'original': str(original), 'files': [], 'skippedLinks': [],
                'policy': 'Copy compiler inputs and documentation; never run code in originals'}
    for folder, directories, filenames in os.walk(original, followlinks=False):
        current = Path(folder)
        kept = []
        for name in sorted(directories):
            path = current/name
            if name.lower() in SKIP_DIRS:
                continue
            attributes = getattr(path.lstat(), 'st_file_attributes', 0)
            if path.is_symlink() or attributes & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400):
                manifest['skippedLinks'].append(path.relative_to(original).as_posix())
            else:
                kept.append(name)
        directories[:] = kept
        for name in sorted(filenames):
            source = current/name
            if source.suffix.lower() not in EXTENSIONS:
                continue
            relative = source.relative_to(original).as_posix()
            if source.is_symlink() or not source.resolve().is_relative_to(original):
                manifest['skippedLinks'].append(relative)
                continue
            data = source.read_bytes()
            target = destination/relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            if source.read_bytes() != data or target.read_bytes() != data:
                raise RuntimeError('Source changed while copying: '+str(source))
            manifest['files'].append({'path': relative, 'bytes': len(data),
                                      'sha256': hashlib.sha256(data).hexdigest()})
    (destination/'corpus-manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    return verify_snapshot(destination)


def analyse_project(project, snapshot, include_dirs=()):
    snapshot = Path(snapshot).resolve()
    project = Path(project).resolve()
    if not project.is_relative_to(snapshot):
        raise ValueError('Project must be inside snapshot')
    cfg = read_project(project)
    root = cfg.pop('root')
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(read_source(project)[0])
    binaries = [v for k,v in parser.items('BINARIES') if k.startswith('file')] if parser.has_section('BINARIES') else []
    row = {**cfg, 'projectPath': project.relative_to(snapshot).as_posix(), 'binaries': binaries,
           'status': 'inventory only; not a successful build', 'missingInputs': [],
           'externalInputs': [], 'externalSearchPaths': [], 'missingSearchPaths': [], 'modules': []}
    candidates = set()
    for name in [*cfg['files'], *cfg['definesFiles'], *binaries]:
        source = (root/name.replace('\\', '/')).resolve()
        if not source.is_relative_to(snapshot):
            row['externalInputs'].append(name)
        elif not source.is_file():
            row['missingInputs'].append(name)
        elif source.suffix.lower() == '.mpas':
            candidates.add(source)
    for name in ['.', *cfg['paths']]:
        directory = (root/name.replace('\\', '/')).resolve()
        if not directory.is_relative_to(snapshot):
            row['externalSearchPaths'].append(name)
        elif not directory.is_dir():
            row['missingSearchPaths'].append(name)
        else:
            candidates.update(directory.glob('*.mpas'))
    flags=set();pld_errors=[]
    try:flags=predefined_flags(cfg['target'])
    except ValueError as exc:pld_errors.append(str(exc))
    row['predefinedFlags']=sorted(flags)
    for name in cfg['definesFiles']:
        path=(root/name.replace('\\','/')).resolve()
        if not path.is_relative_to(snapshot) or not path.is_file():
            pld_errors.append('Defines file not available inside snapshot: '+name)
        else:
            try:flags.update(flags_from_pld(read_source(path)[0],str(path)))
            except (ValueError,UnicodeError) as exc:pld_errors.append(str(exc).replace(str(snapshot),'<snapshot>'))
    row['conditionalFlags']=sorted(flags)
    row['definesErrors']=pld_errors
    row['includeDirectories']=[str(p) for p in include_dirs]
    resolver=IncludeResolver([snapshot],include_dirs)
    sources = {}
    preprocessing={}
    for path in sorted(candidates):
        try:
            text=read_source(path)[0]
            if pld_errors:
                row['modules'].append({'path':path.relative_to(snapshot).as_posix(),'sha256':sha(path),
                                       'frontend':'rejected','code':'PP002','diagnostic':'Project flags could not be resolved'})
                continue
            sources[path],preprocessing[path]=preprocess(text,str(path),flags,include_loader=resolver,known_flags=KNOWN_PREDEFINED)
        except CompatibilityError as exc:
            row['modules'].append({'path':path.relative_to(snapshot).as_posix(),'sha256':sha(path),
                                   'frontend':'rejected','code':exc.code,'line':exc.line,'column':exc.column,
                                   'diagnostic':str(exc).replace(str(snapshot),'<snapshot>')})
        except UnicodeError as exc:
            row['modules'].append({'path':path.relative_to(snapshot).as_posix(), 'sha256':sha(path),
                                   'frontend':'rejected', 'code':'ENC001',
                                   'diagnostic':'Unsupported unmarked source encoding: '+str(exc)})
    # Preprocessing has already tokenized each retained source successfully.
    routines, strings, string_types, record_types, char_types = project_symbols(list(sources.values()), list(sources), with_char_types=True)
    from .callback_project import CallbackProject
    callbacks = CallbackProject(list(sources.values()), list(sources))
    from .string_project import StringProject
    string_storage = StringProject(list(sources.values()), list(sources))
    counts = Counter()
    for path, text in sources.items():
        entry = {'path': path.relative_to(snapshot).as_posix(), 'sha256': sha(path),
                 'preprocessing':public_info(preprocessing[path])}
        try:
            tokens = tokenize(text, str(path))
            lexical = Counter(code for _,code,_ in findings(tokens))
            entry['lexicalOccurrences'] = dict(lexical)
            counts.update(lexical)
            _, mapping = translate(text, str(path), project_routines=routines, project_strings=strings,
                                   project_string_types=string_types, project_records=record_types, project_char_types=char_types, project_callbacks=callbacks, project_string_storage=string_storage, target=cfg['target'])
            entry.update(frontend='accepted', module=mapping['unit'], kind=mapping['kind'])
        except CompatibilityError as exc:
            exc=remap_error(exc,preprocessing[path])
            entry.update(frontend='rejected', code=exc.code, line=exc.line, column=exc.column,
                         diagnostic=str(exc).replace(str(snapshot), '<snapshot>'))
        except ValueError as exc:
            entry.update(frontend='rejected', diagnostic=str(exc))
        row['modules'].append(entry)
    row['lexicalOccurrences'] = dict(counts)
    row['sourceModules'] = len(row['modules'])
    row['frontendAccepted'] = sum(m['frontend'] == 'accepted' for m in row['modules'])
    row['firstDiagnosticCounts'] = dict(Counter(m.get('code','other') for m in row['modules'] if m['frontend']=='rejected'))
    return row
