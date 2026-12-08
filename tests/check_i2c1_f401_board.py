"""Run the SRAM initialization probe on an F401 with PB8/PB9 dedicated to I2C1."""

import argparse
from datetime import datetime, timezone
import json
import re
from unittest.mock import patch

import f401_flash_runner as board
import f401_ram_runner as ram
import run_dma_config as config
import run_i2c1_f401 as probe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe-serial', required=True, help='ST-Link serial authorized for this test')
    args = parser.parse_args()
    if not re.fullmatch(r'[0-9A-Fa-f]{24}', args.probe_serial):
        parser.error('expected a 24-character hexadecimal ST-Link serial')
    serial = args.probe_serial.upper()
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    evidence = probe.WORK/'board'/run_id
    source = config.write(evidence/'inputs'/f'{probe.NAME}.mpas', f'''program {probe.NAME};
var Results: array[0..1] of DWord;
begin
  I2C1_Init_Advanced(100000, @_GPIO_MODULE_I2C1_PB89);
  Results[0]:=42;
  Results[1]:=$600D0099; while true do;
end.
''')
    out = evidence/'release'
    image, symbols, _ = ram.build(source, [], out, 'release', libraries=[probe.LIBRARY])
    simulated, _ = config.observe(out, ram.RAM_TARGET, [*probe.clock_reads(0), *probe.init_writes(16, 80, 17)],
                                  image_name=probe.NAME)
    assert simulated == [42], simulated
    result_address, = [address for label, address in symbols.items() if label.endswith('_$$_RESULTS')]
    fields = {
        'RCC_CFGR': (0x40023808, 0x0000FCFC, 0),
        'GPIOB_MODER': (0x40020400, 0x000F0000, 0x000A0000),
        'GPIOB_OTYPER': (0x40020404, 0x00000300, 0x00000300),
        'GPIOB_OSPEEDR': (0x40020408, 0x000F0000, 0x00050000),
        'GPIOB_PUPDR': (0x4002040C, 0x000F0000, 0),
        'GPIOB_IDR': (0x40020410, 0, 0),
        'GPIOB_AFRH': (0x40020424, 0xFF, 0x44),
        'I2C1_CR1': (0x40005400, 0xFFFF, 1),
        'I2C1_CR2': (0x40005404, 0xFFFF, 16),
        'I2C1_OAR1': (0x40005408, 0xFFFF, 0x4000),
        'I2C1_CCR': (0x4000541C, 0xFFFF, 80),
        'I2C1_TRISE': (0x40005420, 0xFFFF, 17),
        'CFSR': (0xE000ED28, 0xFFFFFFFF, 0),
        'HFSR': (0xE000ED2C, 0xFFFFFFFF, 0),
    }
    with patch.object(board, 'SERIAL', serial), patch.object(ram, 'SERIAL', serial):
        values, metadata = ram.run(image, symbols, result_address, 2, evidence, flash_check=True)
        assert values == [42, 0x600D0099], values
        read_args = [arg for address, _, _ in fields.values() for arg in ('-r32', f'0x{address:08X}', '4')]
        samples = [board.call(evidence, f'peripheral-{index}', *read_args) for index in (1, 2)]
    registers = {}
    for name, (address, mask, expected) in fields.items():
        patterns = [re.search(rf'0x{address:08X}\s*:\s*([0-9a-f]{{8}})', sample, re.I) for sample in samples]
        assert all(patterns), name
        first, second = [int(match[1], 16) for match in patterns]
        assert first & mask == second & mask == expected, (name, first, second, mask, expected)
        registers[name] = {'first': first, 'second': second, 'mask': mask, 'expected': expected}
    metadata.update(status='passed', results=values, registers=registers, evidence=evidence.relative_to(probe.ROOT).as_posix())
    metadata['logs'] = {path.name: board.sha(path) for path in sorted(evidence.glob('*.log'))}
    (probe.ROOT/'reports/i2c1-f401-board.json').write_bytes((json.dumps(metadata, indent=2)+'\n').encode())
    print('F401 I2C1 hardware startup passed:', registers)


if __name__ == '__main__':
    main()
