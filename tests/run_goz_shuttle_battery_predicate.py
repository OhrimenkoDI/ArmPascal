"""Compare GOZ-Shuttle battery record conditions using the archived ARM code."""
import argparse
import itertools
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_PC)

import apc
from audit_shuttle_mainvar import declarations_and_layout, flatten, TARGET
from compat import goz_shuttle_dtcm, goz_window_compile_with
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, read_symbols
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-shuttle-battery-predicate'
LITERALS = tuple(range(0x0800EA10, 0x0800EA30, 4))
NATIVE_ROUTINES = {
    'energy': (0x0800E72C, 0x0800E75A, LITERALS),
    'timer': (0x0800E75A, 0x0800E812, LITERALS),
}
FIELDS = {
    'status': (0x2000F000, 4), 'input': (0x2000F008, 4), 'output': (0x2000F018, 4),
    'voltage': (0x2000F148, 4), 'energy': (0x2000F156, 2), 'timer': (0x2000E9DC, 2),
}
VOLTAGES = (
    0x00000000, 0x80000000, 0x00000001, 0x43897fff, 0x43898000, 0x43898001,
    0x7f800000, 0xff800000, 0x7fc12345, 0x7fa12345,
)
SOURCES = {
    'ShuttleBatteryProbe': """program ShuttleBatteryProbe;
uses uShuttleFlags, uShuttleData;
var TimerNeedOffAKB:Word;

procedure ProbeEnergy;
begin
  if notOnlineAKB then begin
    MainVar.AKBState.ENERGY_PROCENT := 7;
  end else
  if MainVar.AKBState.VAL_U < 275 then begin
    MainVar.AKBState.ENERGY_PROCENT := 5;
  end;
end;

procedure ProbeTimer;
begin
  if (sJOGLIFTBit = 0) and (ixZeroFloor = 1) and
     (((MainVar.AKBState.ENERGY_PROCENT < 25) and (not oxAllOnn)) or
       (MainVar.AKBState.ENERGY_PROCENT < 20) or
       (MainVar.AKBState.VAL_U < 275) or (notOnlineAKB = 1))
  then inc(TimerNeedOffAKB)
  else TimerNeedOffAKB := 0;
end;

begin
  ProbeEnergy;
  ProbeTimer;
  while true do;
end.
""",
    'uShuttleFlags': """unit uShuttleFlags;
interface
var
  MainStatus:DWord; absolute 0x2000F000;
  InpProg:DWord; absolute 0x2000F008;
  OutProg:DWord; absolute 0x2000F018;
  notOnlineAKB:sbit at MainStatus.15;
  sJOGLIFTBit:sbit at MainStatus.17;
  ixZeroFloor:sbit at InpProg.11;
  oxAllOnn:sbit at OutProg.15;
implementation
end.
""",
    'uShuttleData': """unit uShuttleData;
interface
type
  tAKBState=record
    VAL_U,VAL_I0,VAL_T0:Real;
    MSK_STATE,ENERGY_PROCENT:Word;
  end;
  tMainVar=record
    Reserved:array[0..327] of Byte;
    AKBState:tAKBState;
    Tail:array[0..715] of Byte;
  end;
var MainVar:tMainVar; absolute 0x2000F000;
implementation
end.
""",
}


def fixtures():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, source in SOURCES.items():
        path = inputs / (name + '.mpas')
        path.write_bytes(source.replace('\n', '\r\n').encode('ascii'))
        paths.append(path)
    return paths


def run(image, symbols, kind, seed):
    cpu = build_machine(image, symbols)
    cpu.reg_write(UC_ARM_REG_C1_C0_2, 0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    cpu.reg_write(UC_ARM_REG_FPSCR, 0)
    fields = FIELDS.copy()
    if symbols is None:
        start, stop, _ = NATIVE_ROUTINES[kind]
    else:
        start = symbols['P$SHUTTLEBATTERYPROBE_$$_PROBE' + kind.upper()]
        stop = EXIT
        fields['timer'] = (symbols['U_$P$SHUTTLEBATTERYPROBE_$$_TIMERNEEDOFFAKB'], 2)

    names = {address: (name, width) for name, (address, width) in fields.items()}
    for name, (address, width) in fields.items():
        cpu.mem_write(address, seed[name].to_bytes(width, 'little'))
    trace = []

    def memory(core, access, address, width, value, _):
        name, expected = names[address]
        assert width == expected, (name, width, expected)
        if access == UC_MEM_READ:
            value = int.from_bytes(core.mem_read(address, width), 'little')
        trace.append((name, 'read' if access == UC_MEM_READ else 'write', value))

    for address, width in fields.values():
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory, begin=address, end=address+width-1)
    cpu.emu_start(start | 1, stop, count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == stop
    observed = {name: int.from_bytes(cpu.mem_read(address, width), 'little')
                for name, (address, width) in fields.items()}
    return observed, trace, cpu.reg_read(UC_ARM_REG_FPSCR)


def cases(kind):
    if kind == 'energy':
        for voltage, offline in itertools.product(VOLTAGES, (0, 1)):
            yield {'status': offline << 15, 'input': 0, 'output': 0,
                   'voltage': voltage, 'energy': 24, 'timer': 65535}
    else:
        flags = tuple(itertools.product((0, 1), repeat=4))
        for voltage, energy, (jog, floor, output, offline) in itertools.product(
                VOLTAGES, (0, 19, 20, 24, 25, 65535), flags):
            yield {'status': (jog << 17) | (offline << 15), 'input': floor << 11,
                   'output': output << 15, 'voltage': voltage, 'energy': energy, 'timer': 510}


def expected(kind, seed, *, legacy):
    bits = seed['voltage']
    voltage, = struct.unpack('<f', struct.pack('<I', bits))
    nan = (bits & 0x7fffffff) > 0x7f800000
    low_voltage = voltage < 275 or (legacy and nan)
    offline = bool(seed['status'] & 0x8000)
    result = seed.copy()
    if kind == 'energy':
        if offline:
            result['energy'] = 7
        elif low_voltage:
            result['energy'] = 5
    else:
        low_energy = seed['energy'] < 20 or (seed['energy'] < 25 and not seed['output'])
        should_run = not (seed['status'] & 0x20000) and seed['input'] and (
            low_energy or low_voltage or offline)
        result['timer'] = (seed['timer'] + 1) & 0xffff if should_run else 0
    return result


def compare(image, symbols, reference):
    summaries = {}
    for kind in NATIVE_ROUTINES:
        count = 0
        changed = 0
        flag_pairs = set()
        read_orders = set()
        for seed in cases(kind):
            before, reference_trace, reference_fpscr = run(reference, None, kind, seed)
            after, trace, fpscr = run(image, symbols, kind, seed)
            assert before == expected(kind, seed, legacy=True), (kind, seed, before)
            assert after == expected(kind, seed, legacy=False), (kind, seed, after)
            has_nan = (seed['voltage'] & 0x7fffffff) > 0x7f800000
            has_compare = any(name == 'voltage' for name, access, value in trace)
            assert has_compare == (kind == 'timer' or not (seed['status'] & 0x8000))
            assert reference_fpscr == fpscr, (kind, seed, reference_fpscr, fpscr)
            assert bool(fpscr & 1) == (has_nan and has_compare)
            if before == after:
                assert trace == reference_trace, (kind, seed, trace, reference_trace)
            else:
                assert has_nan and has_compare, (kind, seed, before, after)
                if kind == 'energy':
                    assert trace == reference_trace[:-1]
                    assert reference_trace[-1] == ('energy', 'write', 5)
                else:
                    assert trace[:-1] == reference_trace[:-2]
                    assert trace[-1] == ('timer', 'write', 0)
                    assert reference_trace[-2:] == [('timer', 'read', 510), ('timer', 'write', 511)]
                changed += 1
            if has_nan and has_compare:
                flag_pairs.add((reference_fpscr, fpscr))
            archived_reads = tuple(name for name, access, _ in reference_trace if access == 'read')
            current_reads = tuple(name for name, access, _ in trace if access == 'read')
            if kind == 'timer':
                assert set(current_reads) - {'timer'} == {'status', 'input', 'output', 'energy', 'voltage'}, trace
            read_orders.add((archived_reads, current_reads))
            count += 1
        assert changed == {'energy': 2, 'timer': 12}[kind]
        summaries[kind] = {'cases': count, 'NaN differences': changed,
                           'NaN FPSCR pairs': sorted(flag_pairs), 'reads': sorted(read_orders)}
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse', action='store_true')
    args = parser.parse_args()
    _, shape = declarations_and_layout()
    layout = {name: (offset, width) for name, offset, width in flatten(shape[2])}
    assert layout['.AKBState.VAL_U'] == (328, 4)
    assert layout['.AKBState.ENERGY_PROCENT'] == (342, 2)
    reference = native(NATIVE_ROUTINES)
    source, flags, data = fixtures()
    for profile in ('debug', 'release'):
        out = WORK / profile
        if not args.reuse:
            with patch.object(goz_window_compile_with, 'verify_project', return_value={str(source): {}}), patch.object(
                    goz_shuttle_dtcm, 'verify_project', return_value=str(data)):
                apc.build(source, [flags, data], out, profile, target=TARGET.name, dtcm_layout='goz-shuttle')
        binary = out / (source.stem + '.bin')
        symbols = read_symbols(out / (source.stem + '.symbols.txt'))
        print(profile, sha(binary), compare(binary.read_bytes(), symbols, reference))


if __name__ == '__main__':
    main()
