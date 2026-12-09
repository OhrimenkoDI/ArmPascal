"""Compare complete GOZ-Window builds with and without the scoped startup fold."""

import argparse
import json

import apc
from audit_goz_window_startup_fp import (ARM_SHA, WORK, arm_symbols, seed_model, trace)
from build_goz_window import FIXES, INCLUDES, LIBRARIES, SNAPSHOT
from compat.corpus import verify_snapshot
from compat.goz_window_startup_fp import FIX, LIBRARY, TARGET


VARIABLES = ('a','n','cosa','sina','rescosa','ressina','res','b')
HEAVY_FUNCTIONS = ('fpc_sin_real','fpc_cos_real','fpc_ln_real','fpc_exp_real','K_REM_PIO2','REM_PIO2')


def load(out):
    stats = json.loads((out/'build-statistics.json').read_text(encoding='utf-8'))
    data = next(section for section in stats['sections'] if section['name']=='.data')
    symbols = arm_symbols(out/'GOZWindow.symbols.txt')
    variables = {name:symbols[f'U_$P$GOZWINDOW_$$_{name.upper()}'] for name in VARIABLES}
    image = (out/'GOZWindow.bin').read_bytes()
    main = next(row for row in stats['functions'] if row['name']=='main')
    functions = {row['address']:row['name'] for row in stats['functions']}
    calls = [(row['at'],functions.get(row['target'],'')) for row in main['calls'] if row['kind']=='direct']
    entry, = (pc+4 for pc,name in calls if name=='fpc_initializeunits')
    exit, = (pc for pc,name in calls if name.startswith('DRV_ETHERNET_$$_ETHER_INIT$'))
    return image,data,variables,entry,exit,stats,functions,calls


def trace_model(data, fpscr):
    image,section,variables,entry,exit,*_ = data
    observation = trace(seed_model(image,native=False,data_section=section),entry,exit,variables,fpscr=fpscr)
    return [store['bits'] for store in observation['stores']],observation['fpscrAfter']


def flatten(case):
    return [store['bits'] for store in case['stores']],case['fpscrAfter']


def check_link(default, compact):
    old_stats = default[5]
    new_stats,functions,calls = compact[5:]
    for routine in HEAVY_FUNCTIONS:
        assert any(routine in name for name in default[6].values()), routine
        assert not any(routine in name for name in functions.values()), routine
    scoped, = (address for address,name in calls if name.startswith('MIKROGOZWINDOWSTARTUPFP_$$_GOZWINDOWINITFP$'))
    assert compact[3] < scoped < compact[4]
    return old_stats['memory']['flashUsed']-new_stats['memory']['flashUsed']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    pins = (verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES))
    oracle = json.loads((WORK/'oracle.json').read_text(encoding='utf-8'))
    assert oracle['armSha256']==ARM_SHA
    output = {'target':TARGET,'armOracleSha256':ARM_SHA,'profiles':{}}
    for profile in ('debug','release'):
        assembled = {}
        for variant in ('default','compact'):
            out = WORK/'comparison'/profile/variant
            if not args.reuse:
                fixes = FIXES if variant=='default' else (*FIXES,FIX)
                libraries = LIBRARIES if variant=='default' else (*LIBRARIES,LIBRARY)
                apc.build(SNAPSHOT/'GOZWindow.mppar',[],out,profile,include_dirs=(INCLUDES,),
                          fixes=fixes,libraries=libraries)
            assembled[variant] = load(out)
        default,compact = assembled.values()
        delta = check_link(default,compact)
        rows = {}
        for setting,wanted in oracle['arm'].items():
            value = int(setting,16)
            old = trace_model(default,value)
            new = trace_model(compact,value)
            assert old==flatten(wanted), (profile,setting,'default',old,flatten(wanted))
            assert new==old, (profile,setting,'compact',new,old)
            rows[setting] = {'stores':new[0],'fpscrAfter':new[1]}
        output['profiles'][profile] = {'bytesSaved':delta,'defaultBytes':default[5]['memory']['flashUsed'],
              'compactBytes':compact[5]['memory']['flashUsed'],'defaultSha256':default[5]['sha256'],
              'compactSha256':compact[5]['sha256'],'cases':rows}
        print(f'{profile}: {len(rows)} matched Real32/FPSCR paths, {delta} fewer bytes in BIN')
    assert pins==(verify_snapshot(SNAPSHOT),verify_snapshot(INCLUDES))
    (WORK/'comparison.json').write_text(json.dumps(output,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
