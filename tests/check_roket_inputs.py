"""Audit the verified RoketPas snapshot and actual profile commands without running a compiler."""
import argparse
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
import check_roket_current as current
from compat import h743_legacy_double as double, h743_quaternion_constref as quat
from compat import goz_window_legacy_math as math
from compat.armbuild import optimization_flags
from compat.targets import get_target, select_fpu
from compat.device_flags import KNOWN_PREDEFINED, predefined_flags
from compat.fixes import FIX_NAMES
from compat.frontend import tokenize
from compat.includes import IncludeResolver
from compat.libraries import resolve_libraries
from compat.preprocessor import flags_from_pld, preprocess
from compat.project import build_inputs, read_source
from compat.project_scope import plan_imports

WORK = ROOT/'build/inputs-1521'
MODES = ('debug', 'release')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def commands(directory, requested):
    """Observe the runner's default and explicit branches. No subprocess or simulated success."""
    rows = []

    def capture(command, **kwargs):
        require(kwargs.get('cwd') == ROOT, 'Unexpected working directory')
        rows.append(list(command))
        return SimpleNamespace(returncode=1, stdout=b'Static inspection only, compiler not executed.')

    def temporary(*, prefix, dir):
        require(dir == current.BASE.parent, 'Unexpected parent for build results')
        return tempfile.mkdtemp(prefix=prefix, dir=directory)

    argv = [str(current.__file__)]
    if requested:
        argv.extend(['--profile', requested])
    with (patch.object(sys, 'argv', argv),
          patch.object(current, 'subprocess', SimpleNamespace(run=capture, PIPE=None, STDOUT=None)),
          patch.object(current, 'tempfile', SimpleNamespace(mkdtemp=temporary)),
          redirect_stdout(StringIO())):
        require(current.main() == 1, 'Expected unexecuted build to report failure')
    modes = MODES if requested in (None, 'both') else (requested,)
    require(len(rows) == len(modes), f'Wrong profile count for {requested}')
    result = []
    for mode, command in zip(modes, rows):
        output = Path(command[-1])
        require(output.parent.parent == directory and output.name == mode, 'Invalid profile directory')
        require(command[-4:] == ['--profile', mode, '--output', str(output)], 'Profile mismatch')
        saved = output.parent/(mode+'.json')
        require(json.loads(saved.read_bytes()) == command, 'Saved invocation differs from runner')
        result.append(command[:-4])
    return result


def checked_configuration(command):
    base = current.BASE
    require(command[:4] == [sys.executable, '-B', 'apc.py', 'build'], 'Unexpected build route')
    project = Path(command[4])
    require(project.parent == base and project.suffix.lower() == '.mppar', 'Unexpected manifest')
    options = {'--fix': [], '--library': [], '--unit': []}
    for key, value in zip(command[5::2], command[6::2], strict=True):
        require(key in options and value not in options[key], f'Unexpected or duplicate {key} {value}')
        options[key].append(value)
    require(set(options['--fix']) <= set(FIX_NAMES), 'Unknown compiler fix')
    for fix in (double.FIX, math.H743_FIX, quat.FIX):
        require(fix in options['--fix'], f'Missing pinned compatibility option {fix}')
    paths, definitions, search, project_info = build_inputs(project)
    require(not project_info['missingSearchPaths'], 'Missing configured search directory')
    extra = [Path(p).resolve() for p in options['--unit']]
    files = paths + extra
    require(len(set(files)) == len(files), 'Duplicate source selection')
    manifest = json.loads((base/'corpus-manifest.json').read_bytes())
    allowed = {base/row['path'] for row in manifest['files']}
    require(set([project, *files, *definitions]) <= allowed, 'Unverified project input')
    require(all(p.suffix.lower() in ('.pas', '.mpas') for p in files), 'Non-Pascal input')
    libraries = resolve_libraries(options['--library'], project_info['device'])
    require(all(lib.source.is_file() for lib in libraries), 'Missing owned library source')
    return files, paths, definitions, search, project_info, options, libraries, allowed


def audit(command):
    files, declared, definitions, search, project, options, libraries, allowed = checked_configuration(command)
    flags = set()
    for path in definitions:
        flags.update(flags_from_pld(read_source(path)[0], str(path)))
    active = flags | predefined_flags(project['device'])
    resolver = IncludeResolver({p.parent for p in files}, search)
    texts = [read_source(path)[0] for path in files]
    # Run only source guards for the pinned math declarations. Do not apply any edits.
    edits, applied = {}, []
    double.verify(options['--fix'], project['device'])
    double.plan(files, texts, edits, applied)
    math.plan(math.H743_FIX, files, texts, edits, applied)
    quat.plan(files, texts, edits, applied)
    pins = {}
    for entry in applied:
        path = Path(entry['source'])
        require(path in files and sha256(path.read_bytes()).hexdigest() == entry['sha256'],
                f"Unverified pin {entry['id']}")
        pins[entry['id']] = entry['sha256']
    require(set(pins) == {double.FIX, math.H743_FIX, quat.FIX}, 'Incomplete source checks')

    sources, owners, graph, includes = [], {}, {}, set()
    directives = []
    for path, text in zip(files, texts):
        source, info = preprocess(text, str(path), active, include_loader=resolver, known_flags=KNOWN_PREDEFINED)
        sources.append(source)
        directives.extend(info.get('fpuDirectives', ()))
        includes.update(Path(p) for p in info['origins'] if Path(p) != path)
        keys = [t.text.lower() for t in tokenize(source, str(path)) if t.kind not in ('comment', 'space')]
        name = keys[1]
        require(name == path.stem.lower() and name not in owners, f'Unexpected module identity {path.name}')
        owners[name] = path
        graph[name] = set()
        for index, key in enumerate(keys):
            if key == 'uses':
                end = keys.index(';', index+1)
                graph[name].update(set(keys[index+1:end]) - {','})
    require(includes <= allowed, 'Unverified include file')
    imported = set().union(*graph.values())
    missing = imported - owners.keys()
    require(not missing, f'Unresolved USES {sorted(missing)}')
    # Start with the manifest, not the program alone. The driver also imports public units implicitly.
    closure = {p.stem.lower() for p in declared}
    while True:
        new = set().union(*(graph[name] for name in closure)) - closure
        if not new:
            break
        closure.update(new)
    require(closure == set(owners), 'An extra module lies outside the project USES closure')
    _, _, implicit = plan_imports(sources, files)
    unused = allowed - {Path(project['path']), *files, *definitions, *includes}
    return dict(manifest=current.MANIFEST, target=project['device'], clock=project['clockHz'],
                profiles=list(MODES), plannedFpu=select_fpu(get_target(project['device']), 'auto', directives),
                plannedOptions={mode: optimization_flags(project['device'], mode) for mode in MODES},
                declared=len(declared), added=len(files)-len(declared),
                total=len(files), searchPaths=len(search), definitions=[p.name for p in definitions],
                flags=sorted(flags), includes=len(includes), uses=sum(map(len, graph.values())),
                implicit=len(implicit), unused=sorted(p.relative_to(current.BASE).as_posix() for p in unused),
                fixedSources=pins, fixes=options['--fix'], requestedLibraries=options['--library'],
                effectiveLibraries=[lib.id for lib in libraries], compilerExecuted=False)


def archive_check(command, result):
    """Compare local records only. Archived argv and manifest paths are never executed."""
    records = current.BASE.parent
    previous = ROOT/'build/h743-full-checkpoint/RoketPas'
    latest = records/'full-1aw_v1xa'
    _, _, definitions, _, project, options, libraries, _ = checked_configuration(command)
    expected = {lib.unit.lower() for lib in libraries}
    versions = {row['path']: row['sha256'] for row in
                json.loads((previous/'source-verified/corpus-manifest.json').read_bytes())['files']}
    checked = {}
    pinned = set(result['fixedSources'].values())
    for row in json.loads((current.BASE/'corpus-manifest.json').read_bytes())['files']:
        name, digest = row['path'], row['sha256']
        if digest in pinned or current.BASE/name in definitions:
            require(versions.get(name) == digest, f'Archive version mismatch for {name}')
            checked[name] = digest
    require(pinned <= set(checked.values()), 'Missing pinned library in archive')
    stages = {}
    for mode in MODES:
        reference = json.loads((latest/(mode+'.json')).read_bytes())
        require(reference[1:4] == command[1:4] and reference[-4:-1] == ['--profile', mode, '--output']
                and Path(reference[-1]).name == mode, f'Invalid archived profile {mode}')
        require(Path(reference[4]).name == Path(project['path']).name, 'Unexpected archived project')
        # Compare unit paths relative to the copied manifest so relocating the tree is harmless.
        reference_units = [Path(reference[i+1]).relative_to(Path(reference[4]).parent)
                           for i, key in enumerate(reference) if key == '--unit']
        require(reference_units == [Path(path).relative_to(current.BASE) for path in options['--unit']],
                'Additional units differ from recorded command')
        for key in ('--fix', '--library'):
            recorded = [reference[i+1] for i, token in enumerate(reference) if token == key]
            require(set(recorded) <= set(options[key]), f'Missing recorded {key} in {mode}')
        for stage in ('h743-real-call-constref', 'h743-edf-axi-buffer'):
            folder = previous/f'{stage}-{mode}'
            generated = {p.stem.lower() for p in (folder/'generated').glob('*.pas')}
            require(generated, f'Missing generated unit archive {folder}')
            for name, digest in checked.items():
                if digest in pinned:
                    ppu = folder/(Path(name).stem+'.ppu')
                    require(ppu.is_file() and ppu.stat().st_size, f'Missing intermediate PPU {ppu}')
            stages[folder.name] = dict(runtimeMatches=len(generated & expected),
                                       absentFromStage=sorted(expected - generated))
    return dict(unchanged=checked, stages=stages)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archives', action='store_true', help='Also compare local checkpoint archives')
    args = parser.parse_args()
    current.verify()
    WORK.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        rows = [cmd for option in (None, 'both', *MODES) for cmd in commands(Path(tmp), option)]
        require(all(row == rows[0] for row in rows), 'Profile commands disagree on shared options')
        result = audit(rows[0])
        if args.archives:
            result['archives'] = archive_check(rows[0], result)
    current.verify()
    output = Path(tempfile.mkdtemp(prefix='audit-', dir=WORK))/'inputs.json'
    output.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print(output)


if __name__ == '__main__':
    main()
