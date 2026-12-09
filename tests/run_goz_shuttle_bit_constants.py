"""Compare sbit constants and Boolean literal casts with archived Cortex-M7 code."""
import argparse
import itertools
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0

import apc
from audit_shuttle_mainvar import TARGET
from compat import goz_window_compile_with
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, load, read_symbols, store
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-shuttle-bit-constants'
REFERENCE = {
    'FAULT': (0x0800EB6A, 0x0800EBA8, (0x0800EDC4, 0x0800EDC8)),
    'CLEAR': (0x0800EFD6, 0x0800EFEA, (0x0800F0B0, 0x0800F0B4)),
    'TIMER': (0x0800F5A2, 0x0800F624, tuple(range(0x0800F868, 0x0800F880, 4))),
    'STATE': (0x0800F934, 0x0800F96C, (0x0800FB8C, 0x0800FB94)),
}
SOURCES = {
    'ShuttleConstantProbe': """program ShuttleConstantProbe;
uses uShuttleFlags, uShuttleCompile, uShuttleData;
var StateLo, AllFlags:DWord;
    boLeft:sbit at AllFlags.2;
    boRight:sbit at AllFlags.3;
function ProbeFault:Byte;
begin
  Result:=0;
  if (sLeftFault=cOk) and (ServoMoveALM_L=cFault) then begin
    sLeftFault:=cFault;
    Result:=1;
  end;
end;
procedure ProbeClear;
begin
  msTrackGoOn:=Boolean(0);
  TrackSolve50:=Boolean(0);
end;
procedure ProbeTimer;
begin
  if (TimerComp=0) and (ServoMoveMBR_L=Boolean(1)) and (ServoMoveMBR_R=Boolean(1))
     and (ServoMoveRD_L=Boolean(1)) and (ServoMoveRD_R=Boolean(1))
  then begin
    TimerComp:=100 div 20;
    inc(StateLo);
  end;
end;
procedure ProbeState;
begin
  boRight := (MainVar.StateHi=cmdExtractorRigth);
  boLeft := (MainVar.StateHi=cmdExtractorLeft);
end;
begin
  case MainVar.StateHi of
    cmdExtractorLeft, cmdExtractorRigth: begin StateLo:=ProbeFault; end;
  else StateLo:=ProbeFault;
  end;
  ProbeClear;
  ProbeTimer;
  ProbeState;
  while true do;
end.
""",
    'uShuttleFlags': """unit uShuttleFlags;
interface
var
  MainStatus:DWord; absolute 0x2000F000;
  InpUARTProg:DWord; absolute 0x2000F028;
  AllBits:DWord;
  sLeftFault:sbit at MainStatus.29;
  msTrackGoOn:sbit at MainStatus.1;
  TrackSolve50:sbit at AllBits.3;
  ServoMoveALM_L:sbit at InpUARTProg.7;
  ServoMoveRD_L:sbit at InpUARTProg.0;
  ServoMoveRD_R:sbit at InpUARTProg.8;
  ServoMoveMBR_L:sbit at InpUARTProg.1;
  ServoMoveMBR_R:sbit at InpUARTProg.9;
implementation
end.
""",
    'uShuttleCompile': """unit uShuttleCompile;
interface
const cOk=0; cFault=1; cmdExtractorLeft=$CA000000; cmdExtractorRigth=$CC000000;
var TimerComp, TimerSleep0:LongInt;
implementation
end.
""",
    'uShuttleData': """unit uShuttleData;
interface
type tMainVar=record
  Reserved:array[0..187] of Byte;
  StateHi:DWord;
  Tail:array[0..47] of Byte;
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
    fields = {'status': 0x2000F000, 'uart': 0x2000F028,
              'flags': 0x20000000, 'state': 0x2000F0C0, 'timer': 0x2000B97C}
    if symbols is None:
        start, stop, _ = REFERENCE[kind]
    else:
        start = symbols['P$SHUTTLECONSTANTPROBE_$$_PROBE'+kind+('$$BYTE' if kind=='FAULT' else '')]
        stop = EXIT
        for field, name in (('flags','U_$USHUTTLEFLAGS_$$_ALLBITS'),
                            ('state','U_$P$SHUTTLECONSTANTPROBE_$$_STATELO'),
                            ('timer','U_$USHUTTLECOMPILE_$$_TIMERCOMP')):
            fields[field] = symbols[name]
    if kind == 'STATE':
        fields['state'] = 0x2000F0BC
        fields['flags'] = (0x2000E9EC if symbols is None else symbols['U_$P$SHUTTLECONSTANTPROBE_$$_ALLFLAGS'])
    addresses = {address: field for field, address in fields.items()}
    for field, address in fields.items():
        store(cpu, address, seed[field])

    trace = []

    def observe(core, op, address, width, value, _):
        assert width == 4
        if op == UC_MEM_READ:
            trace.append((addresses[address], 'read', load(core, address)))
        else:
            trace.append((addresses[address], 'write', value))

    for address in fields.values():
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, observe, begin=address, end=address+3)

    false_branch = 0x0800EBB0
    if symbols is None and kind == 'FAULT':
        cpu.hook_add(UC_HOOK_CODE, lambda core, *_: core.emu_stop(), begin=false_branch, end=false_branch)
    cpu.emu_start(start | 1, stop, count=2000)
    pc = cpu.reg_read(UC_ARM_REG_PC)
    if kind == 'FAULT' and symbols is None:
        assert pc in (stop, false_branch)
        message = int(pc == stop)
    else:
        assert pc == stop
        message = (cpu.reg_read(UC_ARM_REG_R0) & 255) if kind == 'FAULT' else None
    return {field: load(cpu, address) for field, address in fields.items()}, message, trace


def cases():
    seed = {'status':0x5a5a3501, 'uart':0, 'flags':0x50ffa573, 'state':13, 'timer':0}
    left = 1 << 29
    for bit, alarm in itertools.product((0,1), repeat=2):
        before = dict(seed, status=(seed['status'] & ~left)|(bit<<29), uart=alarm<<7)
        selected = not bit and alarm
        after = dict(before, status=before['status']|left) if selected else before
        yield 'FAULT', before, after, int(selected)
    for track, solve in itertools.product((0,1), repeat=2):
        before = dict(seed, status=(seed['status'] & ~2)|(track<<1), flags=(seed['flags'] & ~8)|(solve<<3))
        yield 'CLEAR', before, dict(before, status=before['status'] & ~2, flags=before['flags'] & ~8), None
    for timer, raw in itertools.product((0,1,0x7fffffff,0x80000000,0xffffffff), range(16)):
        uart = (raw & 3) | ((raw & 12) << 6)
        before = dict(seed, timer=timer, uart=uart)
        after = dict(before, timer=5, state=14) if not timer and raw==15 else before
        yield 'TIMER', before, after, None
    for code, old in itertools.product((0,0xCA000000,0xCB000000,0xCC000000,0xffffffff), (0,4,8,12)):
        flags = (seed['flags'] & ~12) | old
        new = (4 if code==0xCA000000 else 8 if code==0xCC000000 else 0)
        before = dict(seed, flags=flags, state=code)
        yield 'STATE', before, dict(before, flags=(flags & ~12)|new), None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse', action='store_true')
    args = parser.parse_args()
    reference = native(REFERENCE)
    source, *units = fixtures()
    for profile in ('debug','release'):
        out = WORK / profile
        if not args.reuse:
            with patch.object(goz_window_compile_with, 'verify_project', return_value={str(source):{}}):
                apc.build(source, units, out, profile, target=TARGET.name)
        binary = out / (source.stem + '.bin')
        image = binary.read_bytes()
        symbols = read_symbols(out / (source.stem + '.symbols.txt'))
        total = 0
        for kind, seed, expected, message in cases():
            archived = run(reference, None, kind, seed)
            assert archived[:2] == (expected, message), (kind, seed, archived, expected, message)
            actual = run(image, symbols, kind, seed)
            assert actual == archived, (kind, seed, actual, archived)
            total += 1
        print(profile, total, 'matching branches, reads, and writes', sha(binary))


if __name__ == '__main__':
    main()
