"""Verify exact bounded 32-bit F401 clock decoding and DWT delays on ARM."""

import json
import random
from unittest.mock import patch

import apc
from compat.targets import TARGETS
import run_delay_f401 as delay
import run_dma_config as config
import run_goz_f401_tim3 as tim3
import run_uart1 as uart
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/f401-clock-delay-compact'
CASES = ('STM32F401CC', 'STM32F401RC', 'STM32F401RE')
PROFILES = ('release', 'debug')
RCC = delay.RCC_CFGR
PLL = delay.RCC_PLL


def pll_cases():
    # Exact upper limits, less than one Hz over a limit, and valid fractions.
    inputs = [(25000000,25,336,4), (25000001,25,336,4), (4460177,3,226,4),
              (4460176,3,226,4), (7160221,6,362,6), (7160220,6,362,6),
              (1000000,2,192,4), (24999999,25,336,4), (50000001,30,192,4),
              (24000000,24,192,4), (23999999,24,192,4)]
    rng = random.Random(401)
    for _ in range(40):
        m = rng.randrange(2, 50)
        inputs.append((rng.randrange(m*1000000, min(m*2000000,50000000)), m,
                       rng.randrange(185, 438), 2*rng.randrange(1,5)))
    for hz,m,n,p in inputs:
        numerator = hz*n
        ok = (hz<=50000000 and 1000000*m<=hz<=2000000*m and 192<=n<=432 and
              192000000*m<=numerator<=min(432000000,84000000*p)*m)
        cfgr = 0x808A
        cfpll = m | (n << 6) | ((p//2-1) << 16) | (1 << 22)
        sys_hz = numerator//(m*p) if ok else 0
        yield hz, [('read',RCC,4,cfgr),('read',PLL,4,cfpll)], [sys_hz//2,sys_hz//4,sys_hz//2]


def check_clock(target, profile):
    cases = list(pll_cases())
    code = []
    for index,(hz,_,_) in enumerate(cases):
        start = 3*index
        code.extend([f'APCSetF401HseFrequency({hz});', f'APCReadF401Clock(Results[{start}], Results[{start+1}]);',
                     f'Results[{start+2}]:=APCReadF401Apb1Clock();'])
    count = 3*len(cases)
    statements = '\n  '.join(code)
    name = 'ClockExact'
    source = config.write(WORK/'inputs'/(name+'.mpas'), f'''program {name};
var Results: array[0..{count}] of DWord;
begin
  {statements}
  Results[{count}]:=$600D0099; while true do;
end.
''')
    out = WORK/target/profile/'clock'
    built = apc.build(source, [], out, profile, target=target, libraries=['clock-f401'])
    values, _ = config.observe(out, TARGETS[target], [event for _,reads,_ in cases for event in reads*2],
                               image_name=name, result_count=count)
    assert values == [value for _,_,expected in cases for value in expected]
    return {'sha256':built['sha256'], 'cases':len(cases)}


def check_delays(target, profile):
    hz = 25000001
    name = 'DelayExact'
    delays = (0,1,7,999,1000,1001,2501)
    statements = '\n  '.join(f'Delay_ms({value});' for value in delays)
    source = config.write(WORK/'inputs'/(name+'.mpas'), f'''program {name};
var Results: array[0..1] of DWord;
begin
  APCSetF401HseFrequency({hz});
  {statements}
  Results[0]:=42;
  Results[1]:=$600D0099; while true do;
end.
''')
    out = WORK/target/profile/'delay'
    built = apc.build(source, [], out, profile, target=target, libraries=['delay-f401'])
    actual = []
    waits = []
    for value in delays[1:]:
        actual.extend([('read',RCC,4,4),('read',delay.DEMCR,4,0x01000000),('read',delay.CTRL,4,1)])
        count, rest = divmod(value-1, 1000)
        required = [hz+1]*count + [((hz+1)*(rest+1)+999)//1000]
        for cycles in required:
            start = 0xFFFFFF00
            actual.extend(delay.counts(start,start+cycles-1,start+cycles))
        waits.extend(required)
    values,_ = config.observe(out, TARGETS[target], actual, image_name=name, result_count=1)
    assert values == [42]

    for value in ('-1', '4294967296'):
        invalid = config.write(WORK/'inputs'/'invalid'/(value+'.mpas'), f'''program {name};
var Results: array[0..1] of DWord;
begin
  Delay_ms({value});
  Results[0]:=42;
  Results[1]:=$600D0099; while true do;
end.
''')
        invalid_out = out/('invalid-'+value)
        apc.build(invalid, [], invalid_out, profile, target=target, libraries=['delay-f401'])
        config.observe(invalid_out, TARGETS[target], [], image_name=name, halt=True)
    return {'sha256':built['sha256'], 'milliseconds':delays, 'waitCycles':waits,
            'rejectedBeforeMMIO':[-1,4294967296]}


def main():
    cases = [{'target':target,'profile':profile,'clock':check_clock(target,profile),
              'delay':check_delays(target,profile)} for target in CASES for profile in PROFILES]
    uart_report = {'inputHashes':{}, 'images':[]}
    with patch.object(uart,'WORK',WORK/'uart'):
        uart.images(uart_report)
        uart.rounding_probe(uart_report)
    oracle = json.loads((ROOT/'reports/goz-f401-native-debug.json').read_bytes())
    project = ROOT/oracle['runPath']/'inputs/F401.mppar'
    with patch.object(tim3,'WORK',WORK/'gozstend'):
        goz = tim3.compare_images(tim3.BASELINE, project)
    for row in goz:
        symbols = tim3.full.symbols_at(WORK/'gozstend'/row['profile']/'MyProject.symbols.txt')
        assert 'fpc_div_qword' not in symbols
    report = {'status':'passed','hardwareAccessed':False,'images':cases,'gozStend':goz,
              'uartImages':len(uart_report['images']), 'removedSymbol':'fpc_div_qword',
              'compilerSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')}
    (ROOT/'reports/f401-clock-delay-compact.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
