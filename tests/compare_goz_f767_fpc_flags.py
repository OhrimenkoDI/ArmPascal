"""Compare size flags using the installed GOZ-Window W7 Release as the oracle."""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

import apc
from compat import armbuild
from compat.corpus import sha, verify_snapshot
from compat.rtl import ensure_compact_rtl
from compat.targets import get_target
from build_goz_window import INCLUDES, SNAPSHOT
from f767_fpc_flags_checks import compare


ROOT = apc.ROOT
WORK = ROOT/'build/f767-window-fpc-flags'
BASELINE = ROOT/'build/f767-window-trans485-prefix/release/compact'
BASELINE_SHA = '1ad6bd00e3898206e77404db35e7fdb4be855dfd09a2adec9870b496cf0fd67a'
MATRIX = (('O2',('-O2',)),('O2-Os',('-O2','-Os')),('O3-Os',('-O3','-Os')))
TARGET = get_target('STM32F767ZI')


def build_matrix():
    backend = apc.backend()
    known = json.loads((BASELINE/'build-result.json').read_bytes())
    image = BASELINE/'GOZWindow.bin'
    assert (known['target'],known['profile'],known['fpu'],known['sha256']) == (
        TARGET.name,'release',TARGET.hardware_fpu,BASELINE_SHA)
    assert image.stat().st_size==35189 and sha(image)==BASELINE_SHA
    generated = BASELINE/'generated'
    def fingerprint():
        return {p.name:sha(p) for p in generated.iterdir() if p.is_file()}
    source_hashes = fingerprint()
    rtl = ensure_compact_rtl(backend,TARGET.arch,known['fpu'])
    assert json.loads((rtl/'rtl-result.json').read_bytes())['fingerprint']==known['rtlFingerprint']
    actual_checked = backend.checked
    builds = {}
    for variant,flags in MATRIX:
        out = WORK/variant
        calls = []

        def checked(command,*args,**kwargs):
            if Path(command[0]).name.casefold()=='ppcrossarm.exe':
                command = list(command)
                index = command.index('-O2')
                command[index:index+1] = flags
                calls.append([str(part) for part in command])
            return actual_checked(command,*args,**kwargs)

        entry, = generated.glob('GozWindow.pas')
        cfg = {'root':ROOT,'name':'GozWindow','source':entry,'output':out,
               'compiler':ROOT/'fpc-arm/source/compiler/ppcrossarm.exe','rtl':rtl,'board':ROOT/'fpc-arm/board',
               'unitPaths':[generated,ROOT/'compat/runtime'],'target':TARGET.name,'fpu':known['fpu'],
               'interruptBindings':known['interruptBindings'],
               'fixedDTCMRecord':bool(known.get('fixedDTCMRecord')),
               'fixedUART2RxDMABuffer':bool(known.get('fixedUART2RxDMABuffer')),
               'fixedUART5RxDMABuffer':bool(known.get('fixedUART5RxDMABuffer'))}
        with patch.object(backend,'checked',checked):
            result = armbuild.build(cfg,'release',backend)
        assert len(calls)==2
        result = {**known,**result,'optimizationFlags':list(flags)}
        backend.publish_statistics(cfg,result)
        (out/'build-result.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
        (out/'flags-commands.json').write_text(json.dumps(calls,indent=2)+'\n',encoding='utf-8')
        if variant=='O2':
            assert (out/'GOZWindow.bin').read_bytes()==image.read_bytes(),result['sha256']
        builds[variant] = {key:result[key] for key in ('sha256','flashBytes','staticRamBytes','optimizationFlags')}
    assert fingerprint()==source_hashes and sha(image)==BASELINE_SHA
    (WORK/'builds.json').write_text(json.dumps(builds,indent=2)+'\n',encoding='utf-8')
    return builds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    snapshot, includes = verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES)
    builds = json.loads((WORK/'builds.json').read_bytes()) if args.reuse else build_matrix()
    for variant,metadata in builds.items():
        assert sha(WORK/variant/'GOZWindow.bin')==metadata['sha256']
    assert sha(BASELINE/'GOZWindow.bin')==builds['O2']['sha256']==BASELINE_SHA
    result=compare(WORK,builds)
    (WORK/'verification.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))
    assert snapshot==verify_snapshot(SNAPSHOT) and includes==verify_snapshot(INCLUDES)


if __name__=='__main__':
    main()
