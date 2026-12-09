"""Verify the GOZ-Shuttle compound sSafetyPLC RAM bit over its full input domain."""
import argparse
import itertools
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_PC, UC_ARM_REG_R4, UC_ARM_REG_R6,
                               UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10)

import apc
from audit_shuttle_mainvar import PROJECT, TARGET
from compat import goz_shuttle_primitive_with, goz_window_compile_with
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, load, read_symbols, store
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-shuttle-composed-ram-bit'
START, STOP = 0x0800E942, 0x0800EA8E
STATUS, INPUT, UART = 0x2000F000, 0x2000F008, 0x2000F028
TARGET_BIT = 1 << 25
STATUS_BITS = (8, 9, 10, 11, 12, 13, 17, 25)
INPUT_BITS = (23,)
UART_BITS = (7, 15, 23)
REGISTER_STATE = (UC_ARM_REG_R4, UC_ARM_REG_R6, UC_ARM_REG_R7,
                  UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10)
SOURCE = """program ShuttleBitProbe;
uses uShuttleFlags;
procedure Probe;
begin
  @STATEMENT@
end;
begin
  Probe;
  while true do;
end.
"""
FLAGS = """unit uShuttleFlags;
interface
var
  MainStatus:DWord; absolute 0x2000F000;
  InpProg:DWord; absolute 0x2000F008;
  InpUARTProg:DWord; absolute 0x2000F028;
  notOnlineLidFront:sbit at MainStatus.8;
  notOnlineLidBack:sbit at MainStatus.9;
  notOnlineLidData:sbit at MainStatus.10;
  notOnlineLeft:sbit at MainStatus.11;
  notOnlineRight:sbit at MainStatus.12;
  notOnlineLift:sbit at MainStatus.13;
  sJOGLIFTBit:sbit at MainStatus.17;
  sSafetyPLC:sbit at MainStatus.25;
  ixAKBDoor:sbit at InpProg.23;
  ServoMoveALM_L:sbit at InpUARTProg.7;
  ServoMoveALM_R:sbit at InpUARTProg.15;
  ServoLift_ALM:sbit at InpUARTProg.23;
implementation
end.
"""


def fixtures():
    original = PROJECT / 'uMainCycle.mpas'
    assert sha(original) == goz_shuttle_primitive_with.MODULES['umaincycle']
    text = original.read_bytes().decode('cp1251')
    start = text.index('sSafetyPLC :=')
    stop = text.index(';', start) + 1
    statement = text[start:stop].replace('\r\n', '\n')
    files = {'ShuttleBitProbe': SOURCE.replace('@STATEMENT@', statement), 'uShuttleFlags': FLAGS}
    paths = []
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True, exist_ok=True)
    for name, source in files.items():
        path = inputs / (name + '.mpas')
        path.write_bytes(source.replace('\n', '\r\n').encode('ascii'))
        paths.append(path)
    return paths


def values():
    addresses = STATUS, INPUT, UART
    fields = STATUS_BITS, INPUT_BITS, UART_BITS
    masks = tuple(sum(1 << bit for bit in bits) for bits in fields)
    cases = tuple(tuple(itertools.product((0, 1), repeat=len(bits))) for bits in fields)
    for combination in itertools.product(*cases):
        values = (sum(value << bit for value, bit in zip(case, bits))
                  for bits, case in zip(fields, combination))
        seed = {address: (pattern & ~mask) | value
                for address, pattern, mask, value in zip(addresses, (0x4aa5500f,0x55aac031,0x5ca7f003), masks, values)}
        status = seed[STATUS]
        uart = seed[UART]
        if status & (1 << 17):
            selected = bool(status & (1 << 13) or uart & (1 << 23))
        else:
            selected = bool(status & 0x1f00 or uart & 0x8080 or not (seed[INPUT] & (1 << 23)))
        expected = (status & ~TARGET_BIT) | (int(selected) << 25)
        yield seed, expected


def run(image, symbols, seed):
    cpu = build_machine(image, symbols)
    for register in REGISTER_STATE:
        cpu.reg_write(register, STATUS)
    start, stop = (START, STOP) if symbols is None else (
        symbols['P$SHUTTLEBITPROBE_$$_PROBE'], EXIT)
    trace = []
    for address, value in seed.items():
        store(cpu, address, value)

    def access(core, op, address, width, value, _):
        assert address in seed and width == 4, (address, width)
        reading = op == UC_MEM_READ
        if reading:
            value = load(core, address)
        trace.append((address, reading, value))

    for address in seed:
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, access, begin=address, end=address+3)
    cpu.emu_start(start | 1, stop, count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop
    return trace, {address: load(cpu, address) for address in seed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse', action='store_true')
    args = parser.parse_args()
    reference = native({'conditions': (START, 0x0800EA04, (0x0800EA20, 0x0800EA74, 0x0800EA78,
                        0x0800EA7C, 0x0800EA80)), 'write': (0x0800EA84, STOP, (0x0800ED90,))})
    cases = []
    for seed, want in values():
        trace, final = run(reference, None, seed)
        assert final == {**seed, STATUS: want}
        assert len(trace) == 14 and trace[-1] == (STATUS, False, want), trace
        cases.append((seed, want, trace))
    assert len(cases) == 4096
    source, flags = fixtures()
    for profile in ('debug', 'release'):
        out = WORK / profile
        if not args.reuse:
            with patch.object(goz_window_compile_with, 'verify_project', return_value={str(source): {}}):
                apc.build(source, [flags], out, profile, target=TARGET.name)
        binary = out / (source.stem + '.bin')
        image = binary.read_bytes()
        symbols = read_symbols(out / (source.stem + '.symbols.txt'))
        for seed, want, trace in cases:
            new_trace, final = run(image, symbols, seed)
            assert final == {**seed, STATUS: want}, (seed, final, want)
            assert new_trace == trace[:1] + trace[1:3][::-1] + trace[3:], (seed, new_trace, trace)
        print(profile, len(cases), 'matching bit updates and eager read values', sha(binary))


if __name__ == '__main__':
    main()
