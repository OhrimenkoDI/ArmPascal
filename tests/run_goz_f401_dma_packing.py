"""Check packed DMA configuration against the original MMIO and build statistics."""

import json
from unittest.mock import patch

import apc
from compat.targets import TARGETS
import run_dma1_config as dma
import run_dma_config as config
import run_goz_f401_tim3 as tim3


ROOT = tim3.ROOT
WORK = ROOT/'build/dma1-packed'
BASELINE = ROOT/'build/f401-clock-delay-compact/gozstend'
PREFIX = 'MIKRODMA1CONFIGF401_$$_APCWRITEDMA1CONFIGBIT'


def boundary_cases():
    name = 'DmaBatchGuard'
    source = config.write(WORK/'inputs'/(name+'.mpas'), f'''program {name};
var Results: array[0..1] of DWord;
begin
  if Results[0] <> 0 then HTIE_DMA1_S4CR_bit := 1;
  DIR0_DMA1_S4CR_bit := 1;
  CIRC_DMA1_S4CR_bit := 1;
  MINC_DMA1_S4CR_bit := 1;
  Results[0]:=42;
  Results[1]:=$600D0099; while true do;
end.
''')
    target = TARGETS['STM32F401RC']
    control = 0x40026070
    events = [('read',control,4,0), ('write',config.alias(control,6),4,1),
              ('read',control,4,0x40), ('write',config.alias(control,8),4,1),
              ('read',control,4,0x140), ('write',config.alias(control,10),4,1)]
    for profile in ('release','debug'):
        out = WORK/'guard'/profile
        apc.build(source, [], out, profile, target=target.name, libraries=[dma.LIBRARY])
        values,_ = config.observe(out, target, events, image_name=name)
        assert values == [42]
        interrupted = [*events[:2], ('read',control,4,0x41)]
        assert config.observe(out,target,interrupted,image_name=name,halt=True) is None


def startup_sites(output):
    report = json.loads((output/'build-statistics.json').read_bytes())
    functions = report['functions']
    names = {routine['address']:routine['name'] for routine in functions}
    init, = [routine for routine in functions if routine['name'] == tim3.PREFIX+'TIM3DMAINIT']
    sites = {'single':0,'packed':0}
    for site in init['calls']:
        callee = names.get(site.get('target'),'')
        if callee.startswith(PREFIX):
            sites['packed' if callee.startswith(PREFIX+'S$') else 'single'] += 1
    return {'flashBytes':report['memory']['flashUsed'], 'instructionBytes':init['instructionBytes'], **sites}


def main():
    boundary_cases()
    probe = {'images':[], 'negative':[]}
    with patch.object(dma,'WORK',WORK/'probe'):
        source,statements = dma.build_input()
        registers,bits = dma.verify_definitions(probe,statements)
        dma.arm_check(probe,source,statements,registers,bits)
        dma.negative(probe)
    native = json.loads((ROOT/'reports/goz-f401-native-debug.json').read_bytes())
    with patch.object(tim3,'WORK',WORK/'gozstend'):
        results = tim3.compare_images(tim3.BASELINE, ROOT/native['runPath']/'inputs/F401.mppar')
    for row in results:
        profile = row['profile']
        before = startup_sites(BASELINE/profile)
        after = startup_sites(WORK/'gozstend'/profile)
        assert (before['single'],before['packed'],after['single'],after['packed']) == (45,0,1,8)
        assert after['flashBytes'] < before['flashBytes']
        row['statistics'] = {'beforePacking':before, 'afterPacking':after}
    report = {'status':'passed', 'hardwareAccessed':False, 'gozStend':results,
              'dmaProbeScenarios':sum(len(row['checks']) for row in probe['images']),
              'frontendRejections':len(probe['negative']), 'guardCases':4}
    (ROOT/'reports/goz-f401-dma-packing.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print('Packed DMA writes preserve the original MMIO traces and guards.')


if __name__ == '__main__':
    main()
