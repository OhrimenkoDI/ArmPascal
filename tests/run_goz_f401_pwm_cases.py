"""Verify the shared GozStend PWM body in complete Debug and Release images."""

import json
from unittest.mock import patch

from compat.fixes import GOZ_TIM3_PWM_SHA256
import run_goz_f401_dma_packing as dma
import run_goz_f401_tim3 as tim3
from run_systick_legacy import sha


ROOT = tim3.ROOT
WORK = ROOT / 'build/goz-f401-pwm-cases'
FIX = 'goz-share-pwm-cases'
PWM_ROUTINE = tim3.PREFIX + 'SETPWMTIMER$WORD$WORD$WORD$WORD'
CHECKED_VALUES = {'MIKROTIM3REGISTERSF401_$$_APCTIM3WRITE$LONGWORD$INT64',
                  'MIKROTIM3REGISTERSF401_$$_APCTIM3COUNTERVALUE$INT64$$LONGWORD'}


def pwm_sites(out):
    stats = json.loads((out / 'build-statistics.json').read_bytes())
    routines = stats['functions']
    pwm, = (function for function in routines if function['name'] == PWM_ROUTINE)
    callees = {function['address'] for function in routines if function['name'] in CHECKED_VALUES}
    return {
        'pwmThumbBytes': pwm['instructionBytes'],
        'pwmCheckedWriteSites': sum(site.get('target') in callees for site in pwm['calls']),
        'imageDirectCallSites': sum(site.get('target') is not None
                                    for routine in routines for site in routine['calls']),
    }


def main():
    native = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    inputs = ROOT / native['runPath'] / 'inputs'
    for name, digest in native['sourceHashes'].items():
        assert sha(inputs / name) == digest, name
    source = inputs / 'uTim3DMA401.mpas'
    with patch.object(tim3.full, 'WORK', WORK):
        tim3.full.verify_fix(source, FIX, GOZ_TIM3_PWM_SHA256)

    packed = json.loads((ROOT / 'reports/goz-f401-dma-packing.json').read_bytes())
    packed_profiles = {entry['profile']: entry for entry in packed['gozStend']}
    with patch.object(tim3, 'WORK', WORK / 'gozstend'):
        profiles = tim3.compare_images(tim3.BASELINE, inputs / 'F401.mppar', extra_fixes=[FIX])
    for current in profiles:
        profile = current['profile']
        previous = packed_profiles[profile]
        before = dma.WORK / 'gozstend' / profile
        after = WORK / 'gozstend' / profile
        assert sha(before / 'MyProject.bin') == previous['imageSha256']
        assert current['traceSha256'] == previous['traceSha256']
        assert current['staticRamBytes'] == previous['staticRamBytes']
        assert current['flashBytes'] < previous['flashBytes']
        old, new = pwm_sites(before), pwm_sites(after)
        assert (old['pwmCheckedWriteSites'], new['pwmCheckedWriteSites']) == (28, 8)
        assert new['pwmThumbBytes'] < old['pwmThumbBytes']
        assert new['imageDirectCallSites'] < old['imageDirectCallSites']
        init = dma.startup_sites(after)
        assert (init['single'], init['packed']) == (1, 8)
        current.pop('beforeFlashBytes')
        current['packedBaseline'] = {'flashBytes': previous['flashBytes'],
                                     'sha256': previous['imageSha256'], **old}
        current['statistics'] = new
        current['dmaInitSites'] = {'single': init['single'], 'packed': init['packed']}

    report = {'status': 'passed', 'hardwareAccessed': False,
              'fix': FIX, 'sourceSha256': GOZ_TIM3_PWM_SHA256, 'profiles': profiles}
    (ROOT / 'reports/goz-f401-pwm-cases.json').write_bytes((json.dumps(report, indent=2) + '\n').encode())
    print('Shared PWM case body preserves TIM3/DMA traces, RAM and telemetry.', flush=True)


if __name__ == '__main__':
    main()
