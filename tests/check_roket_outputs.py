"""Read-only check of both profiles in a check_roket_current.py full-* directory."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
import apc
import check_roket_current as current
from check_roket_inputs import MODES, audit, checked_configuration, require
from compat.armbuild import validate_image
from compat.fixes import prepare_fixed_sources
from compat.project import read_source
from compat.targets import get_target

WORK = ROOT/'build/outputs-1541'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def arm_elf(path, kind):
    with path.open('rb') as stream:
        header = stream.read(52)
    if len(header) != 52 or header[:7] != b'\x7fELF\x01\x01\x01':
        return False
    offset, = struct.unpack_from('<I', header, 32)
    size, count = struct.unpack_from('<HH', header, 46)
    return (struct.unpack_from('<HH', header, 16) == (kind, 40)
            and offset >= 52 and size == 40 and count > 0
            and offset + size*count <= path.stat().st_size)


def image(out, name, result, work):
    """Regenerate the two wire formats from this ELF in a separate directory."""
    elf, binary, ihex = (out/(name+suffix) for suffix in ('.elf', '.bin', '.hex'))
    require(arm_elf(elf, 2) and Path(result['elf']) == elf, 'Expected a local ARM ELF executable')
    require(result['sha256'] == digest(binary) and binary.stat().st_size == result['flashBytes'],
            'BIN length or SHA-256 differs from result')
    gnu = Path(apc.backend().tools({'root': ROOT})['armGnuBin'])
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        for fmt, expected in (('binary', binary), ('ihex', ihex)):
            dest = Path(tmp)/expected.name
            subprocess.run([gnu/'arm-none-eabi-objcopy.exe', '-O', fmt, elf, dest],
                           capture_output=True, check=True, timeout=60)
            require(dest.read_bytes() == expected.read_bytes(), expected.name+' differs from ELF')
    listing = subprocess.run([gnu/'arm-none-eabi-nm.exe', '-n', elf], capture_output=True,
                             text=True, errors='replace', check=True, timeout=60).stdout
    symbols = {parts[2]: int(parts[0], 16) for line in listing.splitlines() if len(parts := line.split()) == 3}
    target = get_target(result['target'])
    validate_image(target, binary.read_bytes(), symbols)
    require(result['staticRamBytes'] == symbols['_bss_end']-target.ram_base, 'Static RAM total mismatch')
    return {path.name: digest(path) for path in (elf, binary, ihex)}


def snapshot(out):
    files = [p for p in out.rglob('*') if p.is_file()]
    files.extend(out.parent/(out.name+ext) for ext in ('.json', '.log'))
    result = {}
    for path in files:
        if path.is_file():
            require(path.resolve() == path, 'Redirected artifact: '+path.name)
            stat = path.stat()
            result[path] = (stat.st_size, stat.st_mtime_ns)
    return result


def inputs(command):
    info = audit(command)
    files, declared, flags, _, project, options, libraries, _ = checked_configuration(command)
    require(info['total'] == 60 and info['declared'] == 56, 'Unexpected source count')
    project['additionalSources'] = list(map(str, files[len(declared):]))
    prepared, _, _ = prepare_fixed_sources(files, [read_source(p)[0] for p in files], options['--fix'])
    expected = {p.stem.lower(): (p, text) for p, text in zip(files, prepared, strict=True)}
    return info, expected, flags, project, libraries


def verify_mode(root, mode, row, commands, work, cache):
    out = root/mode
    generated = out/'generated'
    argv, log = root/(mode+'.json'), root/(mode+'.log')
    initial = snapshot(out)
    args = read(argv)
    require(args[-4:] == ['--profile', mode, '--output', str(out)], 'Profile or output path mismatch')
    command = tuple(args[:-4])
    commands.append(command)
    if command not in cache:
        cache[command] = inputs(list(command))
    info, sources, flags, project, libraries = cache[command]
    row['inputs'] = len(sources)
    main = Path(project['sources'][0]).stem
    issues = row['issues']
    paths = list(out.rglob('*.map.json'))
    maps = {p.name[:-len('.map.json')].lower(): p for p in paths}
    row['maps'] = len(paths)
    if set(maps) != set(sources) or len(maps) != len(paths):
        issues.append(f'Unexpected map set: missing {sorted(sources.keys()-maps.keys())}, '
                      f'extra {sorted(maps.keys()-sources.keys())}')
    if any(path.parent != generated for path in paths):
        issues.append('Map outside generated directory')
    objects = {p.stem.lower(): p for p in out.glob('*.o')}
    if set(objects.values()) != set(out.rglob('*.o')):
        issues.append('Duplicate object or object outside profile root')
    selected = sources.keys() & objects.keys()
    row['objects'] = len(selected)
    row['commandSha256'] = digest(argv)
    row['missingObjects'] = sorted(sources.keys()-selected)
    runtime = {lib.unit.lower() for lib in libraries}
    other = objects.keys()-sources.keys()
    row['supportObjects'] = sorted(other)
    unknown = other - runtime - {'startup', 'stm32h743', 'mikrotypes', 'mikrocompat', 'mikrostrings',
                                 'apcgpio', 'apcgozwindowreal'}
    if unknown:
        issues.append(f'Unrecognized support objects {sorted(unknown)}')
    if row['missingObjects']:
        issues.append(f'Partial compilation: {len(selected)}/{len(sources)} project objects')
    if missing := sorted(runtime - other):
        issues.append(f'Missing runtime objects {missing}')
    if invalid := [p.name for p in objects.values() if not arm_elf(p, 1)]:
        issues.append(f'Invalid ARM objects {invalid}')
    hashes = {}
    for key in sorted(maps.keys() & sources.keys()):
        path, text = sources[key]
        doc = read(maps[key])
        pas = generated/(doc['unit']+'.pas')
        wanted = 'program' if key == main.lower() else 'unit'
        if (doc['unit'].lower() != key or doc['kind'] != wanted or Path(doc['source']) != path
                or doc['preprocessor']['origins'] != {str(path): text}
                or doc['original'] != doc['preprocessor']['text']
                or not pas.is_file() or pas.read_bytes() != doc['generated'].encode('utf-8')):
            issues.append('Source/map/generated mismatch: '+key)
        if key in selected and initial[objects[key]][1] < initial[maps[key]][1]:
            issues.append('Object predates its map: '+key)
        hashes[key] = digest(maps[key])
    row['mapDigest'] = sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    row['objectSha256'] = {key: digest(objects[key]) for key in sorted(selected)}
    invalid = [p.name for p in initial if p.name.endswith('.invalid') or p.name.startswith('.result-')]
    if invalid:
        issues.append(f'Retired artifacts or incomplete publication: {invalid}')
    marker, statistics = out/'build-result.json', out/'build-statistics.json'
    artifacts = [out/(main+ext) for ext in ('.elf', '.bin', '.hex')]
    required = [marker, statistics, *artifacts, log]
    missing = [p.name for p in required if p not in initial or initial[p][0] == 0]
    if log in initial:
        raw = log.read_bytes()
        first = next((line for line in raw.splitlines() if b'Error:' in line or b'Fatal:' in line), None)
        if first:
            issues.append(first.decode('utf-8', 'replace'))
    if missing:
        issues.append('Missing publication: '+', '.join(missing))
        if marker in initial:
            issues.append('Stale result marker')
        return
    report, stats = read(marker), read(statistics)
    require(report['status'] == 'passed' and report['profile'] == mode and report['target'] == info['target']
            and report['legacyProject'] == project, 'Result does not belong to this invocation')
    require(report['fpu'] == info['plannedFpu'] and report['optimizationFlags'] == list(info['plannedOptions'][mode]),
            'Effective CPU or profile options mismatch')
    require(report['compilerSha256'] == report['rtlCompilerSha256']
            and len(report['compilerSha256']) == 64, 'Inconsistent toolchain identity')
    row['compilerSha256'] = report['compilerSha256']
    require(stats['name'] == main and all(stats[k] == report[k]
            for k in ('profile', 'target', 'sha256', 'fpu', 'optimizationFlags')), 'Statistics mismatch')
    require(set(map(Path, report['preprocessing']['sources'])) == {p for p, _ in sources.values()},
            'Incomplete source report')
    require(report['preprocessing']['definesFiles'] == [{'path': str(p), 'sha256': digest(p)} for p in flags],
            'PLD selection mismatch')
    require([r['id'] for r in report['runtimeLibraries']] == info['effectiveLibraries'], 'Library set changed')
    for lib, spec in zip(report['runtimeLibraries'], libraries, strict=True):
        require(lib['unit'] == spec.unit and digest(generated/(spec.unit+'.pas')) == lib['sha256'],
                'Runtime source mismatch')
    require(b'BUILD OK: '+main.encode()+b';' in raw and json.loads(raw[raw.rfind(b'\n{')+1:]) == report,
            'Runner log does not confirm the published result')
    start, stop = initial[argv][1], initial[log][1]
    require(start <= initial[marker][1] <= stop and all(start <= initial[p][1] <= initial[marker][1]
            for p in [statistics, *artifacts, *paths, *objects.values()]), 'Stale or modified artifacts')
    require(max(initial[p][1] for p in objects.values()) <= initial[artifacts[0]][1],
            'Object newer than executable')
    row['artifacts'] = image(out, main, report, work)
    row['flashBytes'], row['staticRamBytes'] = report['flashBytes'], report['staticRamBytes']
    require(snapshot(out) == initial, 'Outputs changed during inspection')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, help='Path to a full-* directory or its basename')
    request = parser.parse_args().folder
    root = ((current.BASE.parent/request) if request.parent == Path('.') else request).resolve()
    if root.parent != current.BASE.parent or not root.name.startswith('full-') or not root.is_dir():
        parser.error('Expected an existing build/roket-1511/full-* directory')
    current.verify()
    WORK.mkdir(exist_ok=True, parents=True)
    work = Path(tempfile.mkdtemp(prefix='audit-', dir=WORK))
    result = dict(folder=str(root), manifest=current.MANIFEST, profiles={}, status='incomplete')
    commands, cache = [], {}
    for mode in MODES:
        row = result['profiles'][mode] = {'issues': []}
        try:
            verify_mode(root, mode, row, commands, work, cache)
        except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as error:
            row['issues'].append(f'{type(error).__name__}: {error}')
        print(mode, 'maps', row.get('maps'), 'objects', row.get('objects'), '/', row.get('inputs'), flush=True)
        for issue in row['issues']:
            print('  '+issue)
    current.verify()
    if len(set(commands)) > 1 or len({r.get('mapDigest') for r in result['profiles'].values()}) > 1:
        result['error'] = 'Profiles have different commands or translation maps'
        print(result['error'])
    elif not any(row['issues'] for row in result['profiles'].values()):
        if len({r['compilerSha256'] for r in result['profiles'].values()}) != 1:
            result['error'] = 'Profiles used different compilers'
            print(result['error'])
        else:
            result['status'] = 'passed'
    path = work/'outputs.json'
    path.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print(result['status'], path)
    return int(result['status'] != 'passed')


if __name__ == '__main__':
    sys.exit(main())
