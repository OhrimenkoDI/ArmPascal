"""Exercise the STM32F767 I2C2 runtime against recorded startup and a modeled bus."""

import argparse
import hashlib
import json
from pathlib import Path

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3

import apc
from compat import armbuild
from compat.rtl import ensure_compact_rtl
from compat.targets import TARGETS
from run_f767_goz_uart import EXIT, build_machine, load, read_symbols, store


ROOT = apc.ROOT
WORK = ROOT / 'build/f767-i2c2-runtime'
TARGET = TARGETS['STM32F767ZI']
ARCHIVE_SHA = '892bee46ebefcdc37e0b9039ca17f937f0ee145a0c514b94d808d81535b36afd'
SILICON = {
    'rcc': 0x40023800, 'ahb': 0x40023830, 'apb': 0x40023840, 'select': 0x40023890,
    'gpio': 0x40021400, 'type': 0x40021404, 'speed': 0x40021408,
    'pull': 0x4002140C, 'af': 0x40021420, 'cr1': 0x40005800, 'cr2': 0x40005804,
    'timing': 0x40005810, 'isr': 0x40005818, 'icr': 0x4000581C,
    'rx': 0x40005824, 'tx': 0x40005828,
}
START, STOP, READ, AUTOEND = 0x2000, 0x4000, 0x0400, 0x02000000
TXIS, RXNE, NACK, STOPF, TC, BUSY = 2, 4, 16, 32, 64, 0x8000
RAM = 0x20000700
SOURCE = """program I2C2Probe;
{$mode objfpc}{$H-}
uses MikroI2C2F767;
var Buffer: array[0..3] of Byte;
    Value: Byte;
begin
  I2C2_Init_Advanced(100000, @_GPIO_MODULE_I2C2_PF10);
  Value := I2C2_Start;
  if Value=0 then Value := I2C2_Write($53, @Buffer[0], 2, END_MODE_RESTART);
  if Value=0 then I2C2_Read($53, @Buffer[0], 3, END_MODE_STOP);
  while True do;
end.
"""


def call(cpu, address, *values):
    from unicorn.arm_const import UC_ARM_REG_LR

    cpu.reg_write(UC_ARM_REG_LR, EXIT | 1)
    for register, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), values):
        cpu.reg_write(register, value)
    cpu.emu_start(address | 1, EXIT, count=4_000_000)
    assert cpu.reg_read(UC_ARM_REG_PC) == EXIT, 'routine did not return within budget'
    return cpu.reg_read(UC_ARM_REG_R0) & 0xFF


def init_case(image, entry, descriptor, seed, *, clock_ready=True, hsi_starts=True):
    cpu = build_machine(image)
    values = {name: seed for name in ('ahb', 'apb', 'select', 'gpio', 'type', 'speed', 'pull', 'af')}
    values.update(rcc=3 if clock_ready else 0, cr1=1)
    for key, value in values.items():
        store(cpu, SILICON[key], value)
    trace = []

    def memory_hook(machine, kind, address, size, value, _):
        assert size == 4
        if kind == UC_MEM_READ and address == SILICON['rcc'] and hsi_starts:
            if load(machine, address) & 1:
                store(machine, address, load(machine, address) | 2)
        elif kind != UC_MEM_READ:
            trace.append((address, value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory_hook, begin=0x40000000, end=0x4002FFFF)
    call(cpu, entry, 100000, descriptor)
    state = {key: load(cpu, SILICON[key]) for key in values | {'timing': 0}}
    return state, trace


class I2cModel:
    def __init__(self, cpu):
        self.cpu = cpu
        self.mode = 'ok'
        self.status = 0
        self.count = 0
        self.rx = 0x81
        self.direction = False
        self.autoend = False
        self.requests = []
        self.tx = []
        self.clears = []
        self.isr_reads = 0
        self.controls = []
        self.events = []
        self.cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.hook,
                          begin=SILICON['cr1'], end=SILICON['tx'] + 3)

    def transfer_progress(self):
        if self.count:
            self.status = BUSY | (RXNE if self.direction else TXIS)
        else:
            self.status = STOPF if self.autoend else BUSY | TC

    def hook(self, cpu, kind, address, size, value, _):
        assert size == 4
        if kind == UC_MEM_READ:
            if address == SILICON['isr']:
                self.isr_reads += 1
                store(cpu, address, self.status)
            elif address == SILICON['rx']:
                assert self.direction and self.count
                store(cpu, address, self.rx)
                self.rx += 1
                self.count -= 1
                self.transfer_progress()
            return
        assert address != SILICON['isr'], 'ISR is read-only except the TXE flush action'
        if address == SILICON['cr1']:
            self.controls.append(value)
            self.events.append(('control', value))
        elif address == SILICON['cr2']:
            self.requests.append(value)
            self.events.append(('request', value))
            if value & STOP:
                if self.mode != 'stuck':
                    self.status = STOPF
            elif value & START:
                self.count = (value >> 16) & 0xFF
                self.direction = bool(value & READ)
                self.autoend = bool(value & AUTOEND)
                if self.mode == 'nack':
                    self.status = NACK | STOPF
                elif self.mode in ('silent', 'stuck'):
                    self.status = BUSY
                elif self.mode == 'arbitration':
                    self.status = 0x0200
                else:
                    self.transfer_progress()
        elif address == SILICON['tx']:
            assert not self.direction and self.count and 0 <= value <= 255
            self.tx.append(value)
            self.count -= 1
            self.transfer_progress()
        elif address == SILICON['icr']:
            self.clears.append(value)
            self.status &= ~value


def bus_checks(image, entries):
    cpu = build_machine(image)
    store(cpu, SILICON['cr1'], 0xD001)
    bus = I2cModel(cpu)
    cpu.mem_write(RAM, bytes((0x12, 0x34, 0xA5, 0xA5)))
    bus.status = TXIS
    assert call(cpu, entries['start']) == 1
    bus.status = 0
    assert call(cpu, entries['start']) == 0
    assert not bus.events

    assert call(cpu, entries['write'], 0x53, RAM, 2, 0) == 0
    assert bus.tx == [0x12, 0x34] and bus.status == BUSY | TC and not bus.clears
    call(cpu, entries['read'], 0x53, RAM, 3, 1)
    assert list(cpu.mem_read(RAM, 4)) == [0x81, 0x82, 0x83, 0xA5]
    assert bus.requests == [0x000220A6, 0x020324A6]
    assert bus.clears == [STOPF] and bus.controls == [0x1001, 0xD001] * 2

    bus.mode = 'nack'
    assert call(cpu, entries['write'], 0x53, RAM, 1, 1) == 1
    assert bus.clears[-1] == (NACK | STOPF) and bus.requests[-1] != STOP
    cpu.mem_write(RAM, b'\xA5' * 4)
    call(cpu, entries['read'], 0x53, RAM, 3, 1)
    assert list(cpu.mem_read(RAM, 4)) == [0xA5] * 4

    bus.mode = 'silent'
    before = bus.isr_reads
    assert call(cpu, entries['write'], 0x53, RAM, 1, 1) == 1
    assert 32768 <= bus.isr_reads - before < 32800
    assert bus.requests[-1] == STOP and bus.clears[-1] == STOPF

    bus.mode = 'stuck'
    before = len(bus.controls)
    polls = bus.isr_reads
    assert call(cpu, entries['write'], 0x53, RAM, 1, 1) == 1
    assert bus.controls[before:] == [0x1001, 0x1000, 0x1001, 0xD001]
    assert 65536 <= bus.isr_reads - polls < 65570
    bus.status = 0

    bus.mode = 'arbitration'
    before = len(bus.requests)
    assert call(cpu, entries['write'], 0x53, RAM, 1, 1) == 1
    assert bus.clears[-1] == 0x0200 and len(bus.requests) == before + 1

    before = len(bus.events)
    bus.status = BUSY
    assert call(cpu, entries['write'], 0x53, RAM, 1, 1) == 1
    assert call(cpu, entries['write'], 0x80, RAM, 1, 1) == 1
    assert call(cpu, entries['write'], 0x53, 0, 1, 1) == 1
    assert len(bus.events) == before
    return {'readyAndIdle': 2, 'repeatedStartAndStop': 2, 'nack': 2,
            'boundedTimeout': 2, 'arbitration': 1, 'rejected': 3}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    archive = args.archive.read_bytes()
    assert hashlib.sha256(archive).hexdigest() == ARCHIVE_SHA
    seeds = (0, 0xABCDEF10, 0x0771234F)
    reference = [init_case(archive, 0x0800C3CC, 0x0801AB5C, seed)[0] for seed in seeds]
    assert all(state['timing'] == 0x00303D5D for state in reference)
    assert all(state['cr1'] == 0x02001001 for state in reference)

    WORK.mkdir(parents=True, exist_ok=True)
    source = WORK / 'I2C2Probe.pp'
    source.write_bytes(SOURCE.replace('\n', '\r\n').encode('ascii'))
    backend = apc.backend()
    rtl = ensure_compact_rtl(backend, TARGET.arch, TARGET.hardware_fpu)
    result = {}
    for profile in ('debug', 'release'):
        out = WORK / profile
        cfg = {'root': ROOT, 'name': source.stem, 'source': source, 'output': out,
               'compiler': ROOT / 'fpc-arm/source/compiler/ppcrossarm.exe', 'rtl': rtl,
               'board': ROOT / 'fpc-arm/board', 'unitPaths': [ROOT / 'libraries/stm32'],
               'target': TARGET.name, 'fpu': TARGET.hardware_fpu}
        with backend.project_lock(out):
            armbuild.build(cfg, profile, backend)
        image = (out / (source.stem + '.bin')).read_bytes()
        symbols = read_symbols(out / (source.stem + '.symbols.txt'))
        entries = {}
        for op in ('INIT_ADVANCED', 'START', 'WRITE', 'READ'):
            entries[op.lower()], = (addr for sym, addr in symbols.items()
                                     if sym.startswith('MIKROI2C2F767_$$_I2C2_' + op)
                                     and (sym.split('$$_I2C2_')[1].split('$')[0] == op))
        desc, = (addr for sym, addr in symbols.items() if sym.endswith('$$__GPIO_MODULE_I2C2_PF10'))
        for seed, expected in zip(seeds, reference):
            got, events = init_case(image, entries['init_advanced'], desc, seed)
            assert got == {**expected, 'cr1': 0x1001}
            cr1_before_timing = [value for addr, value in events[:next(
                i for i,(addr, _) in enumerate(events) if addr==SILICON['timing'])] if addr==SILICON['cr1']]
            assert cr1_before_timing and all(not value & 1 for value in cr1_before_timing)
        got, _ = init_case(image, entries['init_advanced'], desc, 0, clock_ready=False)
        assert got['rcc'] == 3 and got['cr1'] == 0x1001
        _, events = init_case(image, entries['init_advanced'], desc, 0, clock_ready=False, hsi_starts=False)
        assert events == [(SILICON['rcc'], 1)]
        result[profile] = {'flashBytes': len(image), 'init': len(seeds) + 2, 'bus': bus_checks(image, entries)}

    (WORK / 'result.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
