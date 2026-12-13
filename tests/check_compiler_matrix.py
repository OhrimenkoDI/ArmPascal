"""Reconcile archived reports, snapshot metadata and linked images. No compilation or execution."""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'reports/compiler-matrix-20261213.json'
PROFILES = ('debug', 'release')
CPUS = ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F401RC', 'STM32F401RE',
        'STM32F405RG', 'STM32F407VG', 'STM32F767ZI', 'STM32H743VI', 'STM32H723ZG')
PAIRS = {
    'GozStend': 'goz-f401-mparm-cli/{}',
    'ServoEEPROM': 'servo-f401-otg/{}',
    'GOZ-Window': 'goz-window-arm-compact/{}',
    'GOZ-Shuttle': 'goz-shuttle-arm/{}-windows',
    'GOZ-G2T': 'goz-g2t-arm/{}-windows',
    'Aero15t': 'aero15t-modbus-full/{}',
    'RFGrountH743': 'h743-full-checkpoint/RFGrountH743/full-{}',
}
REPORTS = ('corpus-matrix', 'target-tests-20261209-f405rg', 'with-branch-20261213',
           'h723zg-float-oracle', 'goz-f401-mparm-cli')


def digest(path):
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def check_image(folder, cpu, profile, expected=None):
    marker = folder / 'build-result.json'
    row = {'directory': folder.relative_to(ROOT).as_posix(), 'verified': False,
           'markerSha256': digest(marker), 'externalBinSha256': expected}
    if not row['markerSha256']:
        return row, {}
    meta = read(marker)
    stem = Path(meta['elf']).stem
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', stem):
        raise ValueError(f'Unexpected image name in {marker}')
    binary = folder / (stem + '.bin')
    actual = digest(binary)
    elf = digest(binary.with_suffix('.elf'))
    rtl = meta.get('rtlFingerprint', '')
    compiler = None
    if re.fullmatch('[a-f0-9]{64}', rtl):
        cache = ROOT / 'build/compat-rtl' / rtl[:16] / 'rtl-result.json'
        if cache.is_file():
            record = read(cache)
            if record.get('fingerprint') == rtl:
                compiler = record['inputs']['compilerSha256']
    row.update(name=stem, markerBinSha256=meta.get('sha256'), binSha256=actual, elfSha256=elf,
               profile=profile, fpu=meta.get('fpu'), rtlFingerprint=rtl, rtlCompilerSha256=compiler,
               externalMatch=None if not expected else actual == expected,
               verified=bool(meta.get('status') == 'passed' and meta.get('target') == cpu
                             and meta.get('profile') == profile and elf and actual
                             and actual == meta.get('sha256') and binary.stat().st_size == meta['flashBytes']))
    return row, meta


def bind_project(row, meta, config, manifest_hash):
    legacy = meta.get('legacyProject', {})
    sources = legacy.get('sources', [])
    excluded = legacy.get('excludedUnits', [])
    extras = legacy.get('additionalSources', [])
    basename = lambda path: path.replace('\\', '/').rsplit('/', 1)[-1].casefold()
    names = [basename(s) for s in config['files']]
    retained = [name for name in names if name not in {basename(s) for s in excluded}]
    linked = bool(row['verified'] and manifest_hash and manifest_hash == legacy.get('sha256')
                  and basename(legacy.get('path', '')) == basename(config['project'])
                  and legacy.get('device') == config['target'] and legacy.get('clockHz') == config['clockHz']
                  and len(retained) + len(excluded) == len(names)
                  and [basename(s) for s in sources] == retained)
    row.update(manifestBound=linked, retainedCount=len(sources), excludedCount=len(excluded),
               additionalCount=len(extras), fixes=len(meta.get('sourceFixes', [])),
               ownedLibraries=len(meta.get('runtimeLibraries', [])),
               mparmRecorded=bool(linked and meta.get('mparmInvocation', {}).get('projectSha256') == manifest_hash))


def collect():
    files = {key: ROOT / 'reports' / (key + '.json') for key in REPORTS}
    corpus, targets, branch, floating, cli = [read(files[key]) for key in REPORTS]
    result = {'auditDate': '2026-12-13', 'newBuilds': 0, 'newExecutions': 0, 'newHardwareTests': 0,
              'compilerExeSha256': digest(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
              'reportSha256': {k: digest(v) for k, v in files.items()}, 'cpuProbes': {}, 'projects': {}}
    for cpu in CPUS:
        rows = result['cpuProbes'][cpu] = []
        for profile in PROFILES:
            archive = targets['targets'].get(cpu, {}).get('builds', {}).get(profile + '-TypeProbe', {})
            folder = ROOT/'build/target-tests'/cpu/profile/'TypeProbe'
            row, _ = check_image(folder, cpu, profile, archive.get('sha256'))
            row['archivedChecks'] = archive.get('matches')
            rows.append(row)
            if cpu == 'STM32H723ZG':
                archive = floating['profiles']['auto-' + profile]
                row, _ = check_image(ROOT/'build/h723zg-oracle/auto'/profile, cpu, profile, archive['binSha256'])
                row['archivedChecks'] = len(archive['values'])
                row['archivedModel'] = archive['executionModel']
                rows.append(row)
            for test in branch['rows']:
                if (test['target'], test['profile']) == (cpu, profile):
                    row, _ = check_image(ROOT/'build/with-branch'/cpu/profile, cpu, profile, test['sha256'])
                    row['archivedChecks'] = test['checks']
                    rows.append(row)
    for project in corpus['projects']:
        key = project['id']
        if key not in {*PAIRS, 'RoketPas'}:
            raise ValueError(f'Unknown corpus entry {key}')
        path = ROOT/'legacy-snapshots/autonomy-20261206'/key/'corpus-manifest.json'
        actual = digest(path)
        matches = bool(actual and actual == project['snapshotManifestSha256'])
        hashes = {f['path']: f['sha256'] for f in read(path)['files']} if matches else {}
        entry = result['projects'][key] = {'snapshotManifestSha256': actual, 'manifestMatchesInventory': matches,
                                          'inventoryFileCount': project['copiedFiles'], 'configurations': []}
        for index, config in enumerate(project['configurations']):
            manifest = hashes.get(config['projectPath'])
            summary = {'name': config['project'], 'target': config['target'], 'manifestSha256': manifest,
                       'listedFiles': len(config['files']), 'archivedFrontendAccepted': config['frontendAccepted'],
                       'archivedSourceModules': config['sourceModules'], 'images': []}
            entry['configurations'].append(summary)
            if index or key not in PAIRS:
                continue
            for profile in PROFILES:
                cli_image = next((x for x in cli['images'] if x['profile'] == profile), {}) if key == 'GozStend' else {}
                row, meta = check_image(ROOT/'build'/PAIRS[key].format(profile), config['target'], profile,
                                        cli_image.get('binSha256'))
                bind_project(row, meta, config, manifest)
                summary['images'].append(row)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='Refresh saved inventory instead of comparing')
    args = parser.parse_args()
    data = collect()
    if args.write:
        OUT.write_bytes((json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode())
    elif data != read(OUT):
        raise SystemExit('Evidence changed. Review the archived reports and artifact hashes before refreshing.')
    print('Snapshot manifests:', sum(p['manifestMatchesInventory'] for p in data['projects'].values()))
    print('Profiles with independently recorded probe hashes:',
          sum(any(r['verified'] and r['externalMatch'] and r['profile'] == profile for r in rows)
              for rows in data['cpuProbes'].values() for profile in PROFILES))
    print('Bound project images:', sum(r['manifestBound'] for p in data['projects'].values()
                                      for c in p['configurations'] for r in c['images']))


if __name__ == '__main__':
    main()
