"""Build and compare the complete GOZ-Window envelope CRC optimization."""

import argparse
import json
from statistics import median

import apc
from audit_goz_window_envelopes import BASELINE, BASELINE_SHA, WORK, arm_targets, functional, run_cases
from build_goz_window import INCLUDES, SNAPSHOT
from compat.corpus import sha, verify_snapshot
from compat.goz_window_envelopes import FIX
from f767_fpc_flags_checks import collect
from run_goz_window_tcp_control import FIX as TCP_FIX, FIXES, LIBRARIES


TCP_DEBUG = BASELINE.parent.parent/'debug/candidate'
CANDIDATES = {profile: WORK/profile/'unrolled' for profile in ('debug', 'release')}
BASELINES = {
    'debug': (TCP_DEBUG, '1948ad7cb663ca9a3078404314085e05992b932ea94c9f823a6bfa48117b5f46'),
    'release': (BASELINE, BASELINE_SHA),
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
    functions = {row['name']:row['bytes'] for row in stats['functions'] if row['name'].startswith(
        ('UETHERFUN_$$_SENDBUFHEADCRC32','UETHERFUN_$$_BUILDUDPCRC'))}
    return {'sha256': digest, 'flashBytes': image.stat().st_size, 'staticRamBytes': metadata['staticRamBytes'],
            'functions': functions, 'cases': cases}


def summarize(old,new):
    return {mode: {name: median(row['instructions'] for key,row in value['cases'].items()
                               if key.startswith(mode+':')) for name,value in (('baseline',old),('candidate',new))}
            for mode in ('hex','binary')}


def check_unrelated_paths(candidate):
    oracle = json.loads((WORK.parent/'f767-window-startup-fp/oracle.json').read_bytes())
    baseline,base_counts = collect(BASELINE,oracle)
    trial,trial_counts = collect(candidate,oracle)
    differences = [name for name,trace in baseline.items() if trace!=trial[name]]
    assert not differences,differences
    return {'baseline': base_counts, 'candidate': trial_counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    snapshot, includes = verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES)
    oracle = json.loads((WORK/'oracle.json').read_bytes())['mparm']
    report = {}
    for profile,(baseline,expected) in BASELINES.items():
        candidate = CANDIDATES[profile]
        if not args.reuse:
            apc.build(SNAPSHOT/'GOZWindow.mppar',[],candidate,profile,include_dirs=(INCLUDES,),
                      fixes=(*FIXES,TCP_FIX,FIX),libraries=LIBRARIES,optimize_size=(profile=='release'))
        prior, trial = measure(baseline,expected),measure(candidate)
        assert functional(trial['cases'])==functional(prior['cases'])==functional(oracle)
        assert any('BUILDUDPCRC' in name for name in trial['functions'])
        counts = summarize(prior,trial)
        report[profile] = {'baseline': prior, 'candidate': trial, 'medianInstructions': counts}
        print(profile,len(trial['cases']),'envelopes',prior['flashBytes'],'to',trial['flashBytes'],
              trial['sha256'],counts,flush=True)
    report['releaseRegression'] = check_unrelated_paths(CANDIDATES['release'])
    assert snapshot==verify_snapshot(SNAPSHOT) and includes==verify_snapshot(INCLUDES)
    (WORK/'comparison.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    assert report['release']['candidate']['flashBytes']<report['release']['baseline']['flashBytes']


if __name__=='__main__':
    main()
