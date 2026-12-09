"""Compare GOZ-Shuttle signed and eager input predicates to the mPARM listing."""

import argparse
import itertools
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC

import apc
from audit_goz_shuttle_arpr import FILES
from compat import goz_window_compile_with
from run_f767_goz_uart import EXIT, build_machine, read_symbols, store
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-shuttle-speed-predicate'
START, STOP = 0x0800C506, 0x0800C5C0
LITERALS = tuple(range(0x0800C7BC, 0x0800C7D9, 4))
INPUTS, INDEX = 0x2000F008, 0x2000F03A
TIMER_STOP, TIMER_SLOW = 0x2000E9CE, 0x2000E9D0
PROBE = 'ShuttleSpeedProbe'
STATE = 'uShuttleSpeedState'
INPUT_UNIT = 'uShuttleSpeedInputs'


def fixtures():
    source = FILES[1].read_bytes().decode('cp1251').splitlines()
    body = '\n'.join(line.partition('//')[0].rstrip() for line in source[79:94])
    assert 'WinControlInd < 0' in body and body.count('TimerStop :=') == 2
    files = {
        PROBE: f"""program {PROBE};
uses {STATE}, {INPUT_UNIT};
const c1Sec = 50; c2Sec = 100;
procedure CheckTimers;
begin
{body}
end;
begin CheckTimers; while true do; end.
""",
        STATE: f"""unit {STATE};
interface
type TWindowState = record WinControlInd: Integer; end;
var TimerStop, TimerSlow: Word;
implementation
end.
""",
        INPUT_UNIT: f"""unit {INPUT_UNIT};
interface
var
  InpProg: DWord; absolute 0x2000F008;
  WinControlInd: Integer; absolute 0x2000F03A;
  ixKF1Ready: sbit at InpProg.15;
  ixSlowZoneFL: sbit at InpProg.20;
  ixSlowZoneBR: sbit at InpProg.20;
  ixStopZoneFL: sbit at InpProg.21;
  ixStopZoneBR: sbit at InpProg.21;
implementation
end.
""",
    }
    paths = []
    for name, body in files.items():
        path = WORK / 'inputs' / (name+'.mpas')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.replace('\n','\r\n').encode('ascii'))
        paths.append(path)
    return paths


def check_case(image, symbols, ready, stop, slow, index, counters):
    cpu = build_machine(image, symbols)
    if symbols is None:
        start, end = START, STOP
        timer_stop, timer_slow = TIMER_STOP, TIMER_SLOW
    else:
        start, end = symbols['P$SHUTTLESPEEDPROBE_$$_CHECKTIMERS'], EXIT
        timer_stop = symbols['U_$USHUTTLESPEEDSTATE_$$_TIMERSTOP']
        timer_slow = symbols['U_$USHUTTLESPEEDSTATE_$$_TIMERSLOW']
    inputs = 0xA54255A5 | ready << 15 | slow << 20 | stop << 21
    assert ((inputs>>15)&1, (inputs>>21)&1, (inputs>>20)&1) == (ready, stop, slow)
    store(cpu, INPUTS, inputs)
    cpu.mem_write(INDEX, index.to_bytes(2, 'little', signed=True)+b'\xfe\xfe')
    cpu.mem_write(timer_stop, counters[0].to_bytes(2, 'little'))
    cpu.mem_write(timer_slow, counters[1].to_bytes(2, 'little'))
    trace = []
    names = {INPUTS:'inputs', INDEX:'index', timer_stop:'stop', timer_slow:'slow'}

    def access(core, operation, address, width, value, _):
        read = operation == UC_MEM_READ
        if read:
            value = int.from_bytes(core.mem_read(address, width), 'little')
        trace.append(('read' if read else 'write', names.get(address,address), width, value))

    for address,size in ((INPUTS,4), (INDEX,2), (timer_stop,2), (timer_slow,2)):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, access, begin=address, end=address+size-1)
    cpu.emu_start(start | 1, end, count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) == end
    assert bytes(cpu.mem_read(INDEX,4)) == index.to_bytes(2,'little',signed=True)+b'\xfe\xfe'
    values = tuple(int.from_bytes(cpu.mem_read(address,2),'little') for address in (timer_stop,timer_slow))
    if not ready:
        expected = 100, counters[1]
    elif stop and index < 0:
        expected = 50, counters[1]
    elif slow and index < 0:
        expected = counters[0], 50
    else:
        expected = counters
    assert values == expected, (ready, stop, slow, index, counters, values, expected)
    return trace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse', action='store_true')
    args = parser.parse_args()
    program, *units = fixtures()
    cases = list(itertools.product((0,1), (0,1), (0,1), (-32768,-1,0,1,32767), ((0,0),(0xA771,0xF59C))))
    archived = native({'speed': (START,STOP,LITERALS)})
    expected = [check_case(archived,None,*case) for case in cases]
    for profile in ('debug','release'):
        out = WORK / profile
        if not args.reuse:
            with patch.object(goz_window_compile_with,'verify_project',return_value={str(program):{}}):
                apc.build(program, units, out, profile, target='STM32F767ZI')
        image = (out / (PROBE+'.bin')).read_bytes()
        symbols = read_symbols(out / (PROBE+'.symbols.txt'))
        for case, old in zip(cases,expected):
            new = check_case(image,symbols,*case)
            assert new==old, (profile, case, old, new)
        print(profile, len(cases), 'matching signed decisions and complete access traces')


if __name__ == '__main__':
    main()
