"""Compare disjoint and shared value parameter names using two procedure orders on ARM."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
import check_with_peer_routines as probe
from check_with_stable import digest
from compat.targets import get_target
from check_with_peer_locals import verify_image

WORK = ROOT/'build/with-next'
NAME = probe.NAME
# Reuse peer parameter names with different widths and argument positions.
RENAMES = {'StorageAt':'First', 'CodeA':'sEcOnd', 'CodeB':'BeforeWide', 'Token':'Upper'}


def source_pair(first, calls, size):
    distinct = probe.source_bytes(first, calls, size)
    shared = distinct
    for old, new in RENAMES.items():
        pattern = rb'\b'+old.encode()+rb'\b'
        shared, count = re.subn(pattern, new.encode(), shared)
        assert count == len(re.findall(pattern, probe.PEER.encode())) >= 2
    assert b'SamplePeer(First,sEcOnd,BeforeWide:Word;Upper:DWord);' in shared
    assert probe.owner.GROUPED.encode() in shared
    return {'distinct':distinct, 'shared':shared}


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    calls = probe.peer_arguments()
    expected = probe.reference(calls)
    files = [Path(__file__).resolve(), ROOT/'tests/check_with_peer_routines.py',
             ROOT/'tests/check_with_grouped_params.py', ROOT/'tests/check_with_extra_local.py',
             ROOT/'tests/check_with_stable.py', ROOT/'tests/compare_targets.py', ROOT/'compat/sbit_calls.py',
             ROOT/'tests/check_with_peer_locals.py',
             ROOT/'compat/with_scopes.py', ROOT/'compat/records.py', ROOT/'compat/ram_scopes.py',
             ROOT/'fpc-arm/source/compiler/ppcrossarm.exe']
    rows = []
    for order in ('peer-first', 'owner-first'):
        sources = {}
        for case, data in source_pair(order=='peer-first', calls, len(expected)).items():
            folder = WORK/order/case
            folder.mkdir(parents=True,exist_ok=True)
            source = folder/(NAME+'.mpas')
            source.write_bytes(data)
            files.append(source)
            sources[case] = source
        for name in ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F767ZI', 'STM32H743VI'):
            target = get_target(name)
            for profile in ('debug', 'release'):
                cases, images = {}, {}
                for case, source in sources.items():
                    result, image = verify_image(source, target, profile, expected, calls)
                    if case == 'shared':
                        generated = (source.parent/name/profile/'generated'/(NAME+'.pas')).read_text()
                        assert 'SamplePeer(First,sEcOnd,BeforeWide:Word;Upper:DWord);' in generated
                        assert probe.owner.GROUPED in generated
                    assert (int(result['peer']['entry'],16) < int(result['owner']['entry'],16)) == (order=='peer-first')
                    cases[case], images[case] = result, image
                assert images['distinct'] == images['shared'], (order,name,profile)
                assert cases['distinct'] == cases['shared'], (order,name,profile,cases)
                rows.append(dict(order=order,target=name,profile=profile,identicalBin=True,cases=cases))
                print(order,name,profile,cases['shared']['rtlFingerprint'],flush=True)
    report = dict(inputs={p.relative_to(ROOT).as_posix():digest(p) for p in files}, hardwareTested=False,
                  renames=RENAMES, peerArguments=calls, ownerArguments=probe.owner.ARGUMENTS,
                  callSequence=['peer','owner','peer'], expected=expected, rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
