"""Check the archived floating-point track-stop predicate, including unordered values."""

import argparse
import itertools
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC,
                               UC_ARM_REG_FPSCR, UC_ARM_REG_PC)

import apc
from audit_goz_shuttle_arpr import FILES
from compat import goz_shuttle_track_stop, goz_window_compile_with
from run_goz_shuttle_primitive_with import record
from run_f767_goz_uart import EXIT, build_machine, read_symbols, store
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-shuttle-track-stop'
START, STORE_DONE, NO_STORE = 0x08015430, 0x080154D6, 0x080154D8
LITERALS = (0x08015620, *range(0x08015658, 0x08015671, 4))
POT, TRACK, SPEED, FLAGS, TIMER = 0x2000EE40, 0x2000B934, 0x2000EE44, 0x20000004, 0x2000BAE2
DISTANCE = 48
LOW, HIGH = 0x3A83126F, 0x3D4CCCCD
PROBE = 'ShuttleTrackStopProbe'


def fixture():
    source = FILES[1].read_bytes().decode('cp1251')
    layout = record(source,'tTrackState')
    layout = '\n'.join(line.partition('//')[0].rstrip() for line in layout.splitlines())
    predicate = '\n'.join(line.partition('//')[0].rstrip() for line in source.splitlines()[553:559])
    text = f"""program {PROBE};
type
{layout}
var pot, speedVzad: Real; TrSt: tTrackState; vFlags: DWord; TimerDubFlag: Word;
    oldDubFlag: sbit at vFlags.3;
function TrackFind: Boolean;
begin
  Result := False;
{predicate}
  end;
end;
begin if TrackFind then; while true do; end.
"""
    path = WORK / 'inputs' / (PROBE+'.mpas')
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    return path


def as_float(value):
    return struct.unpack('<f', struct.pack('<I', value))[0]


def unordered_below(bits, threshold):
    return not as_float(bits) >= as_float(threshold)


def expected_stop(pot, distance, flag, timer):
    return (unordered_below(pot, LOW) or unordered_below(distance, LOW)
            or (unordered_below(distance, HIGH) and flag and timer>=10))


def check_case(image, symbols, p, d, f, t):
    cpu = build_machine(image, symbols)
    cpu.reg_write(UC_ARM_REG_C1_C0_2, 0xF00000)
    cpu.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    cpu.reg_write(UC_ARM_REG_FPSCR, 0x00C00000)
    if symbols is None:
        start = START
        pot, track, speed, flags, timer = POT, TRACK, SPEED, FLAGS, TIMER
        unroll_stop = cpu.hook_add(UC_HOOK_CODE, lambda core,*_: core.emu_stop(),
                                   begin=STORE_DONE,end=STORE_DONE)
    else:
        start, = (value for name,value in symbols.items() if name.startswith(f'P${PROBE.upper()}_$$_TRACKFIND'))
        pot, track, speed, flags, timer = (
            symbols[f'U_$P${PROBE.upper()}_$$_{name}'] for name in ('POT','TRST','SPEEDVZAD','VFLAGS','TIMERDUBFLAG'))
    for address,value in ((pot,p), (track, 23), (track+DISTANCE,d), (speed,0x3F800000), (flags,0xA54255A5|f<<3)):
        store(cpu,address,value)
    cpu.mem_write(timer, t.to_bytes(2,'little'))
    trace = []
    names = {pot:'pot', track:'count', track+DISTANCE:'distance', speed:'speed', flags:'flags', timer:'timer'}

    def access(core, operation, address, width, value, _):
        read = operation == UC_MEM_READ
        if read:
            value = int.from_bytes(core.mem_read(address,width),'little')
        trace.append(('read' if read else 'write', names.get(address,address), width, value))

    for address in names:
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, access, begin=address, end=address+1)
    cpu.emu_start(start | 1, NO_STORE if symbols is None else EXIT, count=2000)
    pc = cpu.reg_read(UC_ARM_REG_PC)
    expected_exits = (EXIT,) if symbols is not None else (STORE_DONE,NO_STORE)
    assert pc in expected_exits
    if symbols is None:
        cpu.hook_del(unroll_stop)
    wanted = expected_stop(p, d, f, t)
    writes = [('write','speed',4,0), ('write','count',4,0)] if wanted else []
    assert [event for event in trace if event[0]=='write'] == writes, (p,d,f,t,trace,wanted)
    return trace, cpu.reg_read(UC_ARM_REG_FPSCR)&1


def cases():
    pots = (LOW-1,LOW,LOW+1,0x80000000,0xFF800000,0x7F800000,0x7FC00001,0x7F800001)
    distances = (*pots,HIGH-1,HIGH,HIGH+1,0xFFC00001)
    return itertools.product(pots,distances,(0,1),(0,9,10,0xFFFF))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only', action='store_true')
    args = parser.parse_args()
    image = native({'stop': (START,NO_STORE,LITERALS)})
    observations = [check_case(image,None,*case) for case in cases()]
    print('mPARM',len(observations),'matching track decisions and writes')
    if args.archive_only:
        return
    path = fixture()
    for profile in ('debug','release'):
        out = WORK / profile
        with (patch.object(goz_window_compile_with,'verify_project',return_value={str(path):{}}),
              patch.object(goz_shuttle_track_stop,'source_for_target',return_value=str(path))):
            apc.build(path, [], out, profile, target='STM32F767ZI')
        binary = (out / (PROBE+'.bin')).read_bytes()
        symbols = read_symbols(out / (PROBE+'.symbols.txt'))
        for case, (old, old_ioc) in zip(cases(),observations):
            new, new_ioc = check_case(binary,symbols,*case)
            assert old==new and old_ioc==new_ioc, (profile, case, old, new, old_ioc, new_ioc)
        print(profile,len(observations),'matching track decisions, memory traces and IOC')


if __name__ == '__main__':
    main()
