"""Compare Trans485 MMIO-free dispatch in complete W7 Debug and Release images."""

import argparse
import json
from statistics import median

import apc
from audit_goz_window_trans485 import WORK, arm_scope, make_cases, run_cases
from build_goz_window import FIXES, INCLUDES, LIBRARIES, SNAPSHOT
from compat.corpus import sha, verify_snapshot
from compat.goz_window_commands import FIX, LIBRARY


PROFILE_FIXES = (*FIXES,'goz-window-startup-fp','goz-window-compact-io')
PROFILE_LIBRARIES = (*LIBRARIES,'startup-fp-goz-f767','window-io-f767')


def measure(folder, compact, cases):
    report = json.loads((folder/'build-statistics.json').read_text(encoding='utf-8'))
    functions = report['functions']
    translate, = (function for function in functions if function['name'].startswith('UTRANSLATE_$$_TRANS485$CHAR'))
    if compact:
        classifier, = (function for function in functions if function['name'].startswith('MIKROGOZWINDOWCOMMANDS_$$_GOZWINDOWCOMMAND$'))
        assert sum(call['target']==classifier['address'] for call in translate['calls'])==1
        assert not any('ULIBPROC_$$_TESTFIRSTSTR$' in fn['name'] for fn in functions)
    image = folder/'GOZWindow.bin'
    assert sha(image)==report['sha256'] and image.stat().st_size==report['memory']['flashUsed']
    results = run_cases(image.read_bytes(),arm_scope(folder,compact=compact),cases,
                        compact=compact,measured=True)
    return {'size':report['memory']['flashUsed'],'ram':report['memory']['ramStatic'],'sha256':report['sha256'],
            'trans485Bytes':translate['bytes'],'trans485Calls':len(translate['calls']),'cases':results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',choices=('debug','release'),action='append')
    parser.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    snapshot = verify_snapshot(SNAPSHOT)
    includes = verify_snapshot(INCLUDES)
    oracle = json.loads((WORK/'oracle.json').read_text(encoding='utf-8'))['cases']
    cases = make_cases()
    results = {}
    for profile in (args.profile or ('debug','release')):
        data = {}
        for compact,variant in ((False,'baseline'),(True,'compact')):
            folder = WORK/profile/variant
            if not args.reuse:
                fixes = (*PROFILE_FIXES,FIX) if compact else PROFILE_FIXES
                libraries = (*PROFILE_LIBRARIES,LIBRARY) if compact else PROFILE_LIBRARIES
                apc.build(SNAPSHOT/'GOZWindow.mppar',[],folder,profile,include_dirs=(INCLUDES,),
                          fixes=fixes,libraries=libraries)
            data[variant] = measure(folder,compact,cases)
        baseline, optimized = data['baseline'],data['compact']
        print(profile,len(cases),'dispatch cases, Flash',baseline['size'],'to',optimized['size'])
        assert len(oracle)==len(cases) and optimized['size']<baseline['size']
        for reference,default,new in zip(oracle,baseline['cases'],optimized['cases'],strict=True):
            assert all(reference[key]==default[key]==new[key] for key in ('length','prefixHex','crcGood','dispatch'))
            assert reference['testedPrefixes']==default['testedPrefixes']
        data['counts'] = {}
        for outcome in ('all','matched','none','crc-error'):
            def selected(row):
                if outcome=='all':
                    return True
                if outcome=='matched':
                    return row['dispatch'] not in ('none','crc-error')
                return row['dispatch']==outcome
            stats = {}
            for version in ('baseline','compact'):
                values = [row['executedInstructions'] for row in data[version]['cases'] if selected(row)]
                stats[version] = {'median':median(values),'max':max(values),'sum':sum(values)}
            data['counts'][outcome] = stats
        results[profile] = data
        print(data['counts'])
    assert snapshot==verify_snapshot(SNAPSHOT) and includes==verify_snapshot(INCLUDES)
    (WORK/'comparison.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
