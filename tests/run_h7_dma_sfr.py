"""Run typed STM32H7 DMA and SPI register accesses in neutral ARM images."""

import json
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7

import apc
from compat.frontend import CompatibilityError, translate
from compat.targets import get_target
from run_f767_goz_uart import store


WORK = apc.ROOT / 'build/h7-dma-sfr'
NAME = 'H7DmaSfrProbe'
TARGETS = ('STM32H743VI', 'STM32H723ZG')
DMA1_M0AR, DMA2_NDTR, BDMA_M0AR = 0x4002001C, 0x40020414, 0x58025414
MUX1, MUX2 = 0x40020800, 0x58025800
TXDR, RXDR, I2SCFGR = 0x40013020, 0x40013030, 0x40013050
MARKER_ADDR, MARKER = 0x24010000, 0x6A7B0FA1
PROGRAM = '''program H7DmaSfrProbe;
var
  DMA1Address: dword; absolute $4002001C; volatile; sfr;
  DMA2Count: dword; absolute $40020414; volatile; sfr;
  BDMAAddress: dword; absolute $58025414; sfr; volatile;
  Request1: array [2..4] of dword; absolute $40020808; volatile; sfr;
  Request2: array [0..7] of dword; absolute $58025800; volatile; sfr;
  TxByte: byte; absolute $40013020; volatile; sfr;
  TxHalf: word; absolute $40013020; volatile; sfr;
  TxWord: dword; absolute $40013020; volatile; sfr;
  RxByte: byte; absolute $40013030; volatile; sfr;
  RxHalf: word; absolute $40013030; volatile; sfr;
  RxWord: dword; absolute $40013030; volatile; sfr;
  I2SConfig: dword; absolute $40013050; volatile; sfr;
  First, Second: dword;
begin
  DMA1Address := $30000100;
  BDMAAddress := $38000020;
  Request1[3] := DMA2Count and $FF;
  Request2[7] := DMA2Count and $FF;
  First := Request1[3];
  Second := Request2[7];
  I2SConfig := 0;
  TxByte := RxByte;
  TxHalf := RxHalf;
  TxWord := RxWord;
  TxByte := RxByte;
  System.PLongWord($24010000)^ := $6A7B0000 or ((First and $FF) shl 8) or (Second and $FF);
  while true do;
end.
'''
EXPECTED = [
    ('write', DMA1_M0AR, 4, 0x30000100), ('write', BDMA_M0AR, 4, 0x38000020),
    ('read', DMA2_NDTR, 4, 0x10F), ('write', MUX1 + 12, 4, 0x0F),
    ('read', DMA2_NDTR, 4, 0x1A1), ('write', MUX2 + 28, 4, 0xA1),
    ('read', MUX1 + 12, 4, 0x0F), ('read', MUX2 + 28, 4, 0xA1),
    ('write', I2SCFGR, 4, 0),
    ('read', RXDR, 1, 0xA7), ('write', TXDR, 1, 0xA7),
    ('read', RXDR, 2, 0xBE38), ('write', TXDR, 2, 0xBE38),
    ('read', RXDR, 4, 0x10203040), ('write', TXDR, 4, 0x10203040),
    ('read', RXDR, 1, 0x51), ('write', TXDR, 1, 0x51),
]


def observe(out, target):
    image = (out / (NAME + '.bin')).read_bytes()
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for address, size in ((target.flash_base, target.flash_bytes), (target.ram_base, target.ram_bytes),
                          (0xE000E000, 0x2000), (0x40020000, 0x1000),
                          (0x58025000, 0x1000), (0x40013000, 0x1000)):
        cpu.mem_map(address, size)
    cpu.mem_write(target.flash_base, image)
    stack, reset = struct.unpack_from('<II', image)
    cpu.reg_write(UC_ARM_REG_SP, stack)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    dma_samples = iter((0x10F, 0x1A1))
    spi_samples = iter((0xA7, 0xBE38, 0x10203040, 0x51))
    events, completed = [], []

    def accesses(machine, kind, address, width, value, _context):
        if kind == UC_MEM_READ:
            if address == DMA2_NDTR:
                store(machine, address, next(dma_samples))
            if address == RXDR:
                sample = next(spi_samples)
                machine.mem_write(address, sample.to_bytes(width, 'little'))
            value = int.from_bytes(machine.mem_read(address, width), 'little')
        events.append(('read' if kind == UC_MEM_READ else 'write', address, width, value))

    def stop(machine, _kind, address, width, value, _context):
        if (address, width, value) == (MARKER_ADDR, 4, MARKER):
            completed.append(True)
            machine.emu_stop()

    for page in (0x40020000, 0x58025000, 0x40013000):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, accesses, begin=page, end=page + 0xFFF)
    cpu.hook_add(UC_HOOK_MEM_WRITE, stop, begin=MARKER_ADDR, end=MARKER_ADDR)
    cpu.emu_start(reset, 0, count=2_000_000)
    assert completed == [True] and events == EXPECTED, events
    return events


def reject(target, declaration):
    source = f'program BadDMA; var Reg: {declaration}; volatile; sfr; begin end.'
    try:
        translate(source, target=target)
    except CompatibilityError as error:
        assert error.code == 'MP005', str(error)
    else:
        raise AssertionError((target, declaration))


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK / (NAME + '.mpas')
    source.write_bytes(PROGRAM.replace('\n', '\r\n').encode('ascii'))
    report = {}
    for name in TARGETS:
        target = get_target(name)
        for invalid in ('word; absolute $4002001C', 'dword; absolute $4002001E',
                        'dword; absolute $40020000', 'dword; absolute $30000000',
                        'dword; absolute $40020880', 'array [0..8] of dword; absolute $58025800',
                        'byte; absolute $40013021', 'word; absolute $40013032',
                        'word; absolute $40013050', 'dword; absolute $40013024',
                        'array [0..1] of dword; absolute $40013020'):
            reject(name, invalid)
        for profile in ('debug', 'release'):
            out = WORK / name / profile
            build = apc.build(source, [], out, profile, target=name)
            trace = observe(out, target)
            report[name + '/' + profile] = {'flashBytes': build['flashBytes'], 'accesses': trace}
            print(name, profile, len(trace), 'ordered DMA and SPI register accesses match', flush=True)
    (WORK / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
