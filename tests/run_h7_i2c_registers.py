"""Check explicit I2C bit policies and DMA register addresses in ARM images."""

import json
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC

import apc
from compat.targets import get_target
from run_f767_goz_window_legacy_math import write
from run_goz_f401_full import adxl


NAME = 'I2CRegisterProbe'
WORK = apc.ROOT / 'build/h7-i2c-registers'
UNIT = '''unit I2CAliases;
var EnableI2C: sbit at I2C1_CR1.B0;
    Busy: sbit at I2C1_ISR.B15;
    StopFlag: sbit at I2C1_ISR.B5;
    ClearStop: sbit at I2C1_ICR.B5;
    ClearNack: sbit at I2C1_ICR.B4;
    DMDIS_DMA1_S0FCR_bit: sbit at DMA1_S0FCR.B2;
implementation
end.
'''
SOURCE = '''program I2CRegisterProbe;
uses I2CAliases;
var ResultFlag: DWord;
procedure RunProbe;
begin
  EnableI2C:=1;
  EnableI2C:=0;
  if (Busy=1) and (StopFlag=1) then ResultFlag:=1;
  ClearStop:=1;
  ClearNack:=1;
  ClearNack:=0;
  DMDIS_DMA1_S0FCR_bit:=1;
  DMA1_S0PAR:=@I2C1_RXDR;
  DMA1_S1PAR:=@I2C4_TXDR;
  I2C2_TIMINGR:=$1234;
  I2C3_TIMINGR:=$5678;
  I2C4_TIMINGR:=$9ABC;
end;
begin
  RunProbe;
  while true do;
end.
'''
EXPECTED = (
    ('read', 0x40005400, 0x100), ('write', 0x40005400, 0x101),
    ('read', 0x40005400, 0x101), ('write', 0x40005400, 0x100),
    ('read', 0x40005418, 0x8000), ('read', 0x40005418, 0x20),
    ('write', 0x4000541C, 0x20), ('write', 0x4000541C, 0x10),
    ('read', 0x40020024, 0x20), ('write', 0x40020024, 0x24),
    ('write', 0x40020018, 0x40005424), ('write', 0x40020030, 0x58001C28),
    ('write', 0x40005810, 0x1234), ('write', 0x40005C10, 0x5678),
    ('write', 0x58001C10, 0x9ABC),
)


def verify(output, target):
    image = (output / (NAME + '.bin')).read_bytes()
    symbols = {parts[2]: int(parts[0], 16)
               for line in (output / (NAME + '.symbols.txt')).read_text().splitlines()
               if len(parts := line.split()) == 3}
    main = symbols['PASCALMAIN']
    run, = (value for name, value in symbols.items() if name.endswith('_$$_RUNPROBE'))
    result, = (value for name, value in symbols.items() if name.endswith('_$$_RESULTFLAG'))
    cpu, _ = adxl.prepare_image(image, target, flash_base=target.flash_base, stop_before=main)
    events = []

    def bus(uc, access, addr, width, value, _user):
        i = len(events)
        assert i < len(EXPECTED) and width == 4, (i, addr, width)
        expected = EXPECTED[i]
        if access == UC_MEM_READ:
            assert expected[:2] == ('read', addr), (i, addr, expected)
            value = expected[2]
            uc.mem_write(addr, struct.pack('<I', value))
        current = ('read' if access == UC_MEM_READ else 'write', addr, value)
        assert current == expected, (i, current, expected)
        events.append(current)

    for begin, end in ((0x40000000, 0x40030000), (0x58001000, 0x580027FF)):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, bus, begin=begin, end=end)
    cpu.reg_write(UC_ARM_REG_LR, main | 1)
    cpu.emu_start(run | 1, 0, count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == main
    assert tuple(events) == EXPECTED
    assert cpu.mem_read(result, 4) == bytes((1, 0, 0, 0))
    return events


def main():
    source = write(WORK / (NAME + '.mpas'), SOURCE)
    unit = write(WORK / 'I2CAliases.mpas', UNIT)
    report = {}
    for part in ('STM32H743VI', 'STM32H723ZG'):
        target = get_target(part)
        for profile in ('debug', 'release'):
            out = WORK / part / profile
            result = apc.build(source, [unit], out, profile, target=part,
                               libraries=['i2c-registers-h7', 'uart-dma-registers-h7'])
            events = verify(out, target)
            report[part + '/' + profile] = {'sha256': result['sha256'], 'events': events}
            print(part, profile, len(events), 'verified I2C/DMA accesses', flush=True)
    (WORK / 'machine.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
