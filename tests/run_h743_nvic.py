"""Check every H743 NVIC vector with real Cortex-M7 instructions and MMIO tracing."""
import json

import apc
from compat.interrupts import vector_table
from compat.targets import get_target
from run_nvic import observe, prepare


def main():
    name = 'STM32H743VI'
    target = get_target(name)
    work = apc.ROOT / 'build/h743-nvic'
    source, units = prepare('unit', work)
    table = vector_table(name)
    valid = {row['vectorIndex'] for row in table
             if row['vectorIndex'] >= 16 and row['stHandler'] != '0'}
    inputs = [*range(max(row['vectorIndex'] for row in table) + 2), 255, 256, 65536, 0xFFFFFFFF]
    images = []
    for profile in ('debug', 'release'):
        output = work / profile
        built = apc.build(source, units, output, profile, target=name, libraries=['nvic-h743'])
        cases = [observe(output, target, vector, enable, valid=valid)
                 for vector in inputs for enable in (0, 1)]
        images.append({'profile': profile, 'binSha256': built['sha256'], 'cases': cases})
        print(name, profile, len(cases), 'NVIC cases passed', flush=True)
    (work / 'machine.json').write_text(json.dumps({
        'target': name, 'validExternalVectors': len(valid), 'invalidInputs': len(set(inputs) - valid),
        'hardwareTested': False, 'images': images,
    }, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
