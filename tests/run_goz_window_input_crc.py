"""Measure inlining of the unchanged GOZ-Window input CRC32 update."""

import argparse
import json
from statistics import median

import apc
from audit_goz_window_input_crc import BASELINE, BASELINE_SHA, WORK, arm_targets, functional, run_cases
from build_goz_window import INCLUDES, SNAPSHOT
from compat.corpus import sha, verify_snapshot
from compat.goz_window_envelopes import FIX as ENVELOPE_FIX
from f767_fpc_flags_checks import collect
from run_goz_window_tcp_control import FIX as TCP_FIX, FIXES, LIBRARIES


FIX = 'goz-window-input-crc-inline'
BASELINES = {
    'release': (BASELINE, BASELINE_SHA),
    'debug': (WORK.parent/'f767-window-envelopes/debug/unrolled',
              '36182ad984ceeedfef15d54cbf1095623ee67cbb808ea9acb353afe267d43594'),
}


def measure(folder, expected=None):
    metadata = json.loads((folder/'build-result.json').read_bytes())
    stats = json.loads((folder/'build-statistics.json').read_bytes())
    image = folder/'GOZWindow.bin'
    digest = sha(image)
    assert digest==metadata['sha256']==stats['sha256']
    assert expected is None or digest==expected
    assert len(metadata['legacyProject']['sources'])==25 and not metadata['legacyProject']['excludedUnits']
    symbols,targets = arm_targets(folder)
    cases = run_cases(image.read_bytes(),symbols,targets)
    functions = {row['name']:{'bytes':row['bytes'],'callSites':len(row['calls'])} for row in stats['functions']
                 if row['name'].startswith('UCRC32_$$_CALCCRC32')}
    return {'sha256': digest, 'flashBytes': image.stat().st_size, 'staticRamBytes': metadata['staticRamBytes'],
            'functions': functions, 'cases': cases}


def build_candidate(profile):
    return apc.build(SNAPSHOT/'GOZWindow.mppar',[],WORK/profile/'direct',profile,include_dirs=(INCLUDES,),
                     fixes=(*FIXES,TCP_FIX,ENVELOPE_FIX,FIX),libraries=LIBRARIES,optimize_size=(profile=='release'))


def check_unrelated_paths(candidate):
    oracle = json.loads((WORK.parent/'f767-window-startup-fp/oracle.json').read_bytes())
    baseline,base_counts = collect(BASELINE,oracle)
    trial,trial_counts = collect(candidate,oracle)
    differences = [name for name,trace in baseline.items() if trace!=trial[name]]
    assert not differences,differences
    return {'baseline': base_counts, 'candidate': trial_counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',choices=tuple(BASELINES),action='append')
    parser.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    snapshot, includes = verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES)
    oracle = json.loads((WORK/'oracle.json').read_bytes())['arm']
    report = {}
    for profile in args.profile or BASELINES:
        baseline,expected = BASELINES[profile]
        candidate = WORK/profile/'direct'
        if not args.reuse:
            build_candidate(profile)
        prior, trial = measure(baseline,expected),measure(candidate)
        assert functional(trial['cases'])==functional(prior['cases'])==functional(oracle)
        if profile=='release':
            assert 'UCRC32_$$_CALCCRC32$BYTE$LONGWORD' not in trial['functions']
        median_counts = {k:median(r['instructions'] for n,r in value['cases'].items() if n.startswith('1:'))
                         for k,value in (('baseline',prior),('candidate',trial))}
        report[profile] = {'baseline': prior, 'candidate': trial, 'medianInstructions': median_counts}
        print(profile,len(trial['cases']),'CRC cases',prior['flashBytes'],'to',trial['flashBytes'],
              trial['sha256'],median_counts,flush=True)
    if 'release' in report:
        report['releaseRegression'] = check_unrelated_paths(WORK/'release/direct')
    assert snapshot==verify_snapshot(SNAPSHOT) and includes==verify_snapshot(INCLUDES)
    (WORK/'comparison.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
