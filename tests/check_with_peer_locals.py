"""Compare disjoint and homonymous locals using two procedure orders on ARM."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
import check_with_peer_routines as probe
from check_with_stable import digest
from compat.targets import get_target
import apc

WORK = ROOT/'build/with-peer-locals'
NAME = probe.NAME
# Each reused name has a different width in StoreGrouped and SamplePeer.
RENAMES = {'LeftMask':'sAVEDbYTE', 'RightMask':'SavedWide', 'SavedToken':'SavedHalf'}


def source_pair(first, calls, size):
    distinct = probe.source_bytes(first, calls, size)
    homonyms = distinct
    for old, new in RENAMES.items():
        assert distinct.count(old.encode()) == probe.PEER.count(old) == 3
        homonyms = homonyms.replace(old.encode(), new.encode())
    for name in RENAMES.values():
        assert homonyms.lower().count(name.lower().encode()) == 6
    return {'distinct':distinct, 'homonyms':homonyms}


def verify_image(source, target, profile, expected, peer_calls):
    out = source.parent/target.name/profile
    info = apc.build(source, [], out, profile, target=target.name)
    image = out/(NAME+'.bin')
    assert digest(image) == info['sha256']
    manifest = json.loads((out/'build-result.json').read_bytes())
    assert manifest['sha256'] == info['sha256']
    generated = (out/'generated'/(NAME+'.pas')).read_text()
    assert 'Ptr:=@Item;' in generated and 'with Ptr^ do begin' in generated
    if source.parent.name == 'homonyms':
        assert 'sAVEDbYTE,SavedWide:Word;' in generated and 'SavedByte:Byte;' in generated
        assert 'SavedHalf:DWord;' in generated and 'SavedHalf:Word;' in generated
    direct = probe.owner.observe(out, target, expected)
    peer = probe.trace_order(out, target, int(direct['entry'],16), peer_calls)
    # Check the callee that owns the address binding, separately from the peer.
    asm = (out/(NAME+'.disasm.txt')).read_text()
    body = asm.split('<'+direct['symbol']+'>:\n',1)[1].split('\n\n',1)[0]
    assert re.search(r'\bstrh(?:\.w)?\s+\w+, \[\w+, #10\]', body)
    return dict(sha256=info['sha256'], flash=info['flashBytes'], staticRam=info['staticRamBytes'],
                rtlFingerprint=manifest['rtlFingerprint'], owner=direct, peer=peer), image.read_bytes()


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    calls = probe.peer_arguments()
    expected = probe.reference(calls)
    files = [Path(__file__).resolve(), ROOT/'tests/check_with_peer_routines.py',
             ROOT/'tests/check_with_grouped_params.py', ROOT/'tests/check_with_extra_local.py',
             ROOT/'tests/check_with_stable.py', ROOT/'tests/compare_targets.py', ROOT/'compat/rtl.py',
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
                    assert (int(result['peer']['entry'],16) < int(result['owner']['entry'],16)) == (order=='peer-first')
                    cases[case], images[case] = result, image
                assert images['distinct'] == images['homonyms'], (order,name,profile)
                assert cases['distinct'] == cases['homonyms'], (order,name,profile,cases)
                rows.append(dict(order=order,target=name,profile=profile,identicalBin=True,cases=cases))
                print(order,name,profile,cases['homonyms']['rtlFingerprint'],flush=True)
    report = dict(inputs={p.relative_to(ROOT).as_posix():digest(p) for p in files}, hardwareTested=False,
                  renames=RENAMES, peerArguments=calls, ownerArguments=probe.owner.ARGUMENTS,
                  callSequence=['peer','owner','peer'], expected=expected, rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
