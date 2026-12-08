"""Read the saved GozStend clock metadata and native delay routine."""

import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from compat.corpus import verify_snapshot
from run_systick_legacy import sha


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT/'legacy-snapshots/autonomy-20261206/GozStend'
LST = ROOT/'legacy-snapshots/listings-20261207/GozStend/F401.lst'


def main():
    verify_snapshot(SNAPSHOT)
    project, settings = SNAPSHOT/'F401.mppar', SNAPSHOT/'F401.cfg'
    clock = int(re.search(rb'^Clock=(\d+)\s*$', project.read_bytes(), re.M)[1])
    xml = ET.parse(settings)
    assert xml.findtext('.//DEVICE_NAME') == 'STM32F401RC'
    values = {int(address[1:], 16): int(value[1:], 16) for item in xml.findall('.//VAL')
              for address, value in [item.text.split(':')]}
    pll, rcc = values[0x40023804], values[0x40023808]
    m, n, p, q = pll & 63, (pll >> 6) & 511, 2 * (((pll >> 16) & 3)+1), (pll >> 24) & 15
    assert (pll & (1 << 22)) and rcc & 3 == 2
    assert clock*m*p % n == 0
    inferred_hse = clock*m*p//n
    ahb_shift = (0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 6, 7, 8, 9)[rcc >> 4 & 15]
    shifts = (0, 0, 0, 0, 1, 2, 3, 4)
    apb1_shift, apb2_shift = shifts[rcc >> 10 & 7], shifts[rcc >> 13 & 7]
    inventory = json.loads((LST.parents[1]/'manifest.json').read_bytes())['files']
    entry, = [item for item in inventory if ROOT/item['snapshot'] == LST]
    assert sha(LST) == entry['sha256']
    text = LST.read_text(encoding='cp1251')
    delay = text[text.index('_Delay_1ms:'):text.index('; end of _Delay_1ms')]
    iterations = int(re.search(r'\bMOVW\s+R7, #(\d+)', delay)[1])
    assert (iterations, len(re.findall(r'\bNOP\b', delay))) == (27998, 5)
    assert re.search(r'0x48200001\s+#84000', text) and '___System_CLOCK_IN_KHZ+0' in text
    result = {'status': 'passed static audit', 'projectClockHz': clock, 'pllSource': 'HSE',
              'pllM': m, 'pllN': n, 'pllP': p, 'pllQ': q, 'inferredHseHz': inferred_hse,
              'ahbDivider': 1 << ahb_shift, 'apb1Divider': 1 << apb1_shift, 'apb2Divider': 1 << apb2_shift,
              'nativeDelay1msLoopIterations': iterations, 'nativeDelay1msTrailingNops': 5,
              'mcuFlagEntries': {f'0x{k:08X}': f'0x{v:08X}' for k, v in values.items()},
              'inputSha256': {p.relative_to(ROOT).as_posix(): sha(p) for p in (project, settings, LST)},
              'hardwareClockMeasured': False}
    assert (m, n, p, q, inferred_hse, ahb_shift, apb1_shift, apb2_shift) == (25, 336, 4, 7, 25000000, 0, 1, 0)
    (ROOT/'reports/goz-f401-clock-audit.json').write_bytes((json.dumps(result, indent=2)+'\n').encode())
    print(result['status'], 'HSE inferred 25 MHz; preserved Delay_1ms loop has', iterations, 'iterations')


if __name__ == '__main__':
    main()
