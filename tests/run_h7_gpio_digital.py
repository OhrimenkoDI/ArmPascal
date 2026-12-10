"""Check machine GPIO configuration and clock readback on H743/H723."""

import json
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

import apc
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_goz_f401_full import adxl


NAME = 'DigitalGPIOProbe'
WORK = apc.ROOT / 'build/h7-gpio-digital'
SOURCE = '''program DigitalGPIOProbe;
procedure RunProbe;
begin
  GPIO_Digital_Output(@GPIOE_BASE, _GPIO_PINMASK_3 or _GPIO_PINMASK_12);
  GPIO_Digital_Input(@GPIOA_BASE, _GPIO_PINMASK_0);
  GPIO_Digital_Output(@GPIOE_BASE, 0);
end;
begin
  RunProbe;
  while true do;
end.
'''
AHB4ENR = 0x580244E0
INITIAL = {
    AHB4ENR: 0x80,
    0x58021000: 0xFFFFFFFF, 0x58021004: 0xFFFF,
    0x58021008: 0x55555555, 0x5802100C: 0xAAAAAAAA,
    0x58020000: 0xFFFFFFFE, 0x5802000C: 0x55555555,
}
EXPECTED = (
    ('read', AHB4ENR, 0x80), ('write', AHB4ENR, 0x90), ('read', AHB4ENR, 0x90),
    ('read', 0x58021004, 0xFFFF), ('write', 0x58021004, 0xEFF7),
    ('read', 0x58021008, 0x55555555), ('write', 0x58021008, 0x575555D5),
    ('read', 0x5802100C, 0xAAAAAAAA), ('write', 0x5802100C, 0xA8AAAA2A),
    ('read', 0x58021000, 0xFFFFFFFF), ('write', 0x58021000, 0xFDFFFF7F),
    ('read', AHB4ENR, 0x90), ('write', AHB4ENR, 0x91), ('read', AHB4ENR, 0x91),
    ('read', 0x5802000C, 0x55555555), ('write', 0x5802000C, 0x55555554),
    ('read', 0x58020000, 0xFFFFFFFE), ('write', 0x58020000, 0xFFFFFFFC),
)


def verify(output, target):
    image = (output / (NAME + '.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0], 16)
               for line in (output / (NAME + '.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    main = symbols['PASCALMAIN']
    run, = (value for name, value in symbols.items() if name.endswith('_$$_RUNPROBE'))
    cpu, _ = adxl.prepare_image(image, target, flash_base=target.flash_base, stop_before=main)
    for address, value in INITIAL.items():
        cpu.mem_write(address, struct.pack('<I', value))
    events = []

    def data(uc, access, address, width, value, _user):
        assert width == 4 and address in INITIAL
        read = access == UC_MEM_READ
        if read:
            value, = struct.unpack('<I', uc.mem_read(address, width))
        events.append(('read' if read else 'write', address, value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, data, begin=0x58020000, end=0x580247FF)
    cpu.reg_write(UC_ARM_REG_LR, main | 1)
    cpu.emu_start(run | 1, 0, count=3000)
    assert cpu.reg_read(UC_ARM_REG_PC) == main
    assert tuple(events) == EXPECTED, events
    return events


def main():
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    report = {}
    for part in ('STM32H743VI', 'STM32H723ZG'):
        target = get_target(part)
        for profile in ('debug', 'release'):
            out = WORK / part / profile
            result = apc.build(source, [], out, profile, target=part, libraries=('gpio-h7',))
            events = verify(out, target)
            report[part + '/' + profile] = {'sha256': result['sha256'], 'events': events}
            print(part, profile, len(events), 'verified digital GPIO accesses', flush=True)
    (WORK / 'machine.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
