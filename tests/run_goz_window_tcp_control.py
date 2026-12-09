"""Verify the shared GOZ-Window ACK/FIN implementation in both complete profiles."""

import argparse
import hashlib
import json
from statistics import median

import apc
from audit_goz_window_tcp_control import ARM_SHA, REFERENCE_ARM, WORK, arm_targets, functional, run_cases
from build_goz_window import INCLUDES, SNAPSHOT
from compat.corpus import sha, verify_snapshot
from compat.goz_window_tcp_control import FIX
from f767_fpc_flags_checks import collect
from run_goz_window_trans485 import PROFILE_FIXES, PROFILE_LIBRARIES


FIXES = (*PROFILE_FIXES,'goz-window-command-prefixes')
LIBRARIES = (*PROFILE_LIBRARIES,'goz-commands-f767')
BASELINES = {
    'debug': (apc.ROOT/'build/f767-window-trans485-prefix/debug/compact',
              'b8f18e20d98f88eb01e4338c179a8402c761b20777c99f937d22a641851adc37'),
    'release': (REFERENCE_ARM,ARM_SHA),
}


def measure(folder, expected_sha=None):
    metadata = json.loads((folder/'build-result.json').read_bytes())
    stats = json.loads((folder/'build-statistics.json').read_bytes())
    image = folder/'GOZWindow.bin'
    assert sha(image)==metadata['sha256']==stats['sha256']
    if expected_sha is not None:
        assert expected_sha==metadata['sha256']
    symbols,targets = arm_targets(folder)
    frames = run_cases(image.read_bytes(),symbols,targets)
    functions = [row for row in stats['functions'] if row['name'].startswith('DRV_ETHERNET_$$_SENDTCP')]
    return {'sha256':sha(image),'flashBytes':image.stat().st_size,'ramBytes':metadata['staticRamBytes'],
            'frames':frames,'controlFunctions':{row['name']:row['bytes'] for row in functions
                                                if any(mode in row['name'] for mode in ('FIN$','ACK$','FLAGS$'))}}


def summary(rows):
    return {mode:{'instructionsMedian':median(r['instructions'] for r in rows if r['mode']==mode),
                  'peakStack':max(r['maxTransientStack'] for r in rows if r['mode']==mode)}
            for mode in ('ack','fin')}


def check_release_regressions(candidate):
    fp_oracle = json.loads((WORK.parent/'f767-window-startup-fp/oracle.json').read_bytes())
    expected, baseline_counts = collect(REFERENCE_ARM, fp_oracle)
    observed, candidate_counts = collect(candidate, fp_oracle)
    differences = [name for name, trace in expected.items() if trace != observed[name]]
    assert not differences, differences
    trace_sha = hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest()
    result = {'traceSha256': trace_sha, 'baseline': baseline_counts, 'candidate': candidate_counts}
    (WORK/'full-release-regression.json').write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print('Release startup, I/O, UART, DMA, IRQ and Trans485 traces match', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    snapshot, includes = verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES)
    oracle = json.loads((WORK/'oracle.json').read_bytes())
    results = {}
    for profile,(baseline,baseline_sha) in BASELINES.items():
        destination = WORK/profile/'candidate'
        if not args.reuse:
            built = apc.build(SNAPSHOT/'GOZWindow.mppar',[],destination,profile,include_dirs=(INCLUDES,),
                              fixes=(*FIXES,FIX),libraries=LIBRARIES,optimize_size=(profile=='release'))
            assert len(built['legacyProject']['sources'])==25 and not built['legacyProject']['excludedUnits']
        prior, candidate = measure(baseline,baseline_sha),measure(destination)
        assert functional(candidate['frames'])==functional(prior['frames'])==functional(oracle['mparm'])
        assert candidate['flashBytes']<prior['flashBytes']
        assert any('FLAGS$' in name for name in candidate['controlFunctions'])
        results[profile] = {'baseline':prior,'candidate':candidate, 'counts':{
            'baseline':summary(prior['frames']),'candidate':summary(candidate['frames'])}}
        print(profile,len(candidate['frames']),'frames',prior['flashBytes'],'to',candidate['flashBytes'],
              candidate['sha256'],results[profile]['counts'],flush=True)
    check_release_regressions(WORK/'release/candidate')
    assert snapshot==verify_snapshot(SNAPSHOT) and includes==verify_snapshot(INCLUDES)
    (WORK/'comparison.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
