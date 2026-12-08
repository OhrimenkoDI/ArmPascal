"""Check static TIM3 addresses and guarded writes in compiled F401 images."""

from collections import Counter
import json
from unittest.mock import patch

import run_goz_f401_dma_packing as dma
import run_goz_f401_pwm_cases as pwm
import run_goz_f401_tim3 as tim3
import run_tim3_registers as registers
from run_systick_legacy import sha


ROOT = tim3.ROOT
WORK = ROOT / 'build/goz-f401-tim3-write'
REGISTER_UNIT = 'MIKROTIM3REGISTERSF401_$$_'


def call_sites(folder):
    stats = json.loads((folder / 'build-statistics.json').read_bytes())
    functions = stats['functions']
    targets = {routine['address']: routine['name'].removeprefix(REGISTER_UNIT).split('$', 1)[0]
               for routine in functions if routine['name'].startswith(REGISTER_UNIT)}
    sites = Counter(targets[site['target']] for routine in functions for site in routine['calls']
                    if site.get('target') in targets)
    return {
        'tim3RegisterCalls': dict(sites),
        'imageDirectCallSites': sum(site.get('target') is not None
                                    for routine in functions for site in routine['calls']),
    }


def main():
    native = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    inputs = ROOT / native['runPath'] / 'inputs'
    for name, digest in native['sourceHashes'].items():
        assert sha(inputs / name) == digest, name
    baseline = json.loads((ROOT / 'reports/goz-f401-pwm-cases.json').read_bytes())
    before = {row['profile']: row for row in baseline['profiles']}
    with patch.object(tim3, 'WORK', WORK / 'gozstend'):
        profiles = tim3.compare_images(tim3.BASELINE, inputs / 'F401.mppar', extra_fixes=[pwm.FIX])
    for result in profiles:
        profile = result['profile']
        prev = before[profile]
        out = WORK / 'gozstend' / profile
        old_out = pwm.WORK / 'gozstend' / profile
        assert sha(old_out / 'MyProject.bin') == prev['imageSha256']
        assert result['traceSha256'] == prev['traceSha256']
        assert result['staticRamBytes'] == prev['staticRamBytes']
        assert result['flashBytes'] < prev['flashBytes']
        old, new = call_sites(old_out), call_sites(out)
        assert old['tim3RegisterCalls'] == {'APCTIM3WRITE': 8, 'APCTIM3WRITESCALEDCOMPARE': 8,
                                          'APCTIM3COMPAREADDRESS': 5, 'STOREREGISTER': 2}
        assert new['tim3RegisterCalls'] == {'APCTIM3COUNTERVALUE': 8, 'APCTIM3SCALEDCOUNT': 8}
        assert new['imageDirectCallSites'] < old['imageDirectCallSites']
        init = dma.startup_sites(out)
        assert (init['single'], init['packed']) == (1, 8)
        result.pop('beforeFlashBytes')
        result['previous'] = {'sha256': prev['imageSha256'], 'flashBytes': prev['flashBytes'], **old}
        result['statistics'] = new

    probe = {'images': [], 'negative': []}
    with patch.object(registers, 'WORK', WORK / 'registers'):
        registers.arm_check(probe, registers.build_input())
        registers.negative(probe)
    report = {'status': 'passed', 'hardwareAccessed': False, 'profiles': profiles,
              'registerProbes': probe['images'], 'negative': probe['negative']}
    (ROOT / 'reports/goz-f401-tim3-writes.json').write_bytes((json.dumps(report, indent=2) + '\n').encode())
    print('Direct TIM3 writes preserve guarded ARM execution and full TIM3/DMA traces.')


if __name__ == '__main__':
    main()
