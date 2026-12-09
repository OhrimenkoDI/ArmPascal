"""Measure the byte-stream Internet checksum in complete GOZ-Window builds."""

import argparse
import json
from statistics import median

import apc
from audit_goz_window_input_crc import WORK as INPUT_CRC_WORK
from audit_goz_window_internet_checksum import BASELINE, BASELINE_SHA, WORK, arm_target, functional, run_cases
import audit_goz_window_tcp_control as tcp
from build_goz_window import INCLUDES, SNAPSHOT
from compat.corpus import sha, verify_snapshot
from compat.goz_window_envelopes import FIX as ENVELOPE_FIX
from compat.goz_window_ether_casts import CHECKSUM_FIX as FIX
from f767_fpc_flags_checks import collect
from run_goz_window_input_crc import FIX as INPUT_CRC_FIX, FIXES, LIBRARIES, TCP_FIX


BASELINES = {
    'release': (BASELINE, BASELINE_SHA),
    'debug': (INPUT_CRC_WORK/'debug/direct', '7a6f022b05c5e164628c78df8bd18d66aa86d21f10db9336fd99cba3ef743f55'),
}


def measure(folder, expected=None):
    metadata = json.loads((folder/'build-result.json').read_bytes())
    stats = json.loads((folder/'build-statistics.json').read_bytes())
    image = folder/'GOZWindow.bin'
    digest = sha(image)
    assert digest==metadata['sha256']==stats['sha256']
    assert expected is None or digest==expected
    assert len(metadata['legacyProject']['sources'])==25 and not metadata['legacyProject']['excludedUnits']
    code = image.read_bytes()
    symbols,entry = arm_target(folder)
    cases = run_cases(code,symbols,entry)
    linked, = (row for row in stats['functions'] if row['address']==entry and row['name'].endswith('CHECKSUM$PBYTE$WORD$WORD'))
    _,targets = tcp.arm_targets(folder)
    frames = tcp.run_cases(code,symbols,targets)
    return {'sha256': digest, 'flashBytes': image.stat().st_size, 'staticRamBytes': metadata['staticRamBytes'],
            'routineBytes': linked['bytes'], 'routineCallSites': len(linked['calls']), 'cases': cases, 'frames': frames}


def build_candidate(profile):
    return apc.build(SNAPSHOT/'GOZWindow.mppar',[],WORK/profile/'candidate',profile,include_dirs=(INCLUDES,),
                     fixes=(*FIXES,TCP_FIX,ENVELOPE_FIX,INPUT_CRC_FIX,FIX),libraries=LIBRARIES,
                     optimize_size=(profile=='release'))


def check_release_regressions():
    fp_oracle = json.loads((WORK.parent/'f767-window-startup-fp/oracle.json').read_bytes())
    baseline,base_counts = collect(BASELINE,fp_oracle)
    candidate,candidate_counts = collect(WORK/'release/candidate',fp_oracle)
    differences = [section for section in baseline if baseline[section]!=candidate[section]]
    assert not differences,differences
    return {'baseline':base_counts,'candidate':candidate_counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',choices=tuple(BASELINES),action='append')
    parser.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    snapshot, includes = verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES)
    oracle = json.loads((WORK/'oracle.json').read_bytes())['mparm']
    tcp_oracle = json.loads((tcp.WORK/'oracle.json').read_bytes())['mparm']
    report = {}
    for profile in args.profile or BASELINES:
        baseline,expected = BASELINES[profile]
        if not args.reuse:
            build_candidate(profile)
        prior, trial = measure(baseline,expected),measure(WORK/profile/'candidate')
        assert functional(trial['cases'])==functional(prior['cases'])==functional(oracle)
        assert tcp.functional(trial['frames'])==tcp.functional(prior['frames'])==tcp.functional(tcp_oracle)
        assert trial['routineCallSites']==prior['routineCallSites']==0 or profile=='debug'
        medians = {mode: {name:median(row['instructions'] for row in case['frames'] if row['mode']==mode)
                          for name,case in (('baseline',prior),('candidate',trial))} for mode in ('ack','fin')}
        report[profile] = {'baseline':prior,'candidate':trial,'tcpInstructionMedians':medians}
        print(profile,len(trial['cases']),'checksums',len(trial['frames']),'frames',
              prior['flashBytes'],'to',trial['flashBytes'],trial['sha256'],medians,flush=True)
    if 'release' in report:
        report['releaseRegression'] = check_release_regressions()
    assert snapshot==verify_snapshot(SNAPSHOT) and includes==verify_snapshot(INCLUDES)
    (WORK/'comparison.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
