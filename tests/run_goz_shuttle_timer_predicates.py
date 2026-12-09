"""Compare three GOZ-Shuttle timer and RAM-bit statements to mPARM code."""
import argparse
import itertools
import re
import struct
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC

import apc
from audit_aero15t_dtcm_startup import machine_bytes
from audit_shuttle_mainvar import LISTING, LISTING_SHA, TARGET
from compat import goz_window_compile_with as existing
from compat.corpus import sha
from run_f767_goz_uart import EXIT, FLASH, build_machine, read_symbols


WORK=apc.ROOT/'build/f767-shuttle-timer-predicates'
NATIVE_CODE={
    'Ready':(0x0800E350,0x0800E376,(0x0800E444,0x0800E448)),
    'Lidar':(0x0800E468,0x0800E482,(0x0800E69C,0x0800E6A0)),
    'Beep':(0x0800E5A6,0x0800E5EA,(0x0800E6B0,0x0800E6DC,0x0800E6E0,0x0800E6E4)),
}
NATIVE_GLOBALS={
    'Ready':{'timer':(0x2000E9CC,2),'input':(0x2000F008,4)},
    'Lidar':{'lidar':(0x2000F0CA,2),'flags':(0x20000000,4)},
    'Beep':{'flags':(0x20000000,4),'status':(0x2000F000,4),
            'stop':(0x2000E9CE,2),'beep':(0x2000E9D4,2)},
}
STATEMENTS={
    'Ready':'  if (TimerDCDrive>0) and (ixKF1Ready) then dec(TimerDCDrive);',
    'Lidar':'  sNaviLost := MainVar.LidarTimer = 0;',
    'Beep':'  if (msTrackGoOn or RotateGoOn) and (TimerStop>0) and (TimerBeep=0) then TimerBeep := 50;',
}
SOURCES={
    'ShuttleTimerProbe':"""program ShuttleTimerProbe;
uses uShuttleFlags, uShuttleData;
@ROUTINES@
begin ProbeReady; ProbeLidar; ProbeBeep; while true do; end.
""",
    'uShuttleFlags':"""unit uShuttleFlags;
interface
var
  TimerDCDrive,TimerStop,TimerBeep:Word;
  InputState:DWord; absolute 0x2000F008;
  MainStatus:DWord; absolute 0x2000F000;
  AllBits:DWord;
  ixKF1Ready:sbit at InputState.15;
  sNaviLost:sbit at AllBits.5;
  RotateGoOn:sbit at AllBits.4;
  msTrackGoOn:sbit at MainStatus.1;
implementation
end.
""",
    'uShuttleData':"""unit uShuttleData;
interface
type tMainVar=record
  Reserved:array[0..201] of Byte;
  LidarTimer:Word;
  Tail:array[0..35] of Byte;
end;
var
  MainVar:tMainVar; absolute 0x2000F000;
implementation
end.
""",
}


def fixtures():
    inputs=WORK/'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    routines='\n'.join(f'procedure Probe{name};\nbegin\n{code}\nend;'
                     for name,code in STATEMENTS.items())
    paths=[]
    for name,source in SOURCES.items():
        path=inputs/(name+'.mpas')
        path.write_bytes(source.replace('@ROUTINES@',routines).replace('\n','\r\n').encode('ascii'))
        paths.append(path)
    return paths


def native(blocks=NATIVE_CODE, *, listing=LISTING, checksum=LISTING_SHA):
    assert sha(listing)==checksum
    text=listing.read_text(encoding='cp1251')
    decoded=re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)', text,re.M)
    rows={int(address,16):(opcode,operand) for address,opcode,operand in decoded}
    data=bytearray(0x20000)
    for begin,end,literals in blocks.values():
        data[begin-FLASH:end-FLASH]=machine_bytes(rows,begin,end)
        for address in literals:
            opcode,_=rows[address]
            first,second=int(opcode[:4],16),int(opcode[4:],16)
            data[address-FLASH:address-FLASH+4]=struct.pack('<HH',first,second)
    return bytes(data)


def run(image,symbols,kind,values):
    cpu=build_machine(image,symbols)
    if symbols is None:
        start,end,_=NATIVE_CODE[kind]
        addresses=NATIVE_GLOBALS[kind]
    else:
        start=symbols[f'P$SHUTTLETIMERPROBE_$$_PROBE{kind.upper()}']
        end=EXIT
        flags=symbols['U_$USHUTTLEFLAGS_$$_ALLBITS']
        addresses={
            'Ready':{'timer':(symbols['U_$USHUTTLEFLAGS_$$_TIMERDCDRIVE'],2),
                     'input':(0x2000F008,4)},
            'Lidar':{'lidar':(0x2000F0CA,2),'flags':(flags,4)},
            'Beep':{'flags':(flags,4),'status':(0x2000F000,4),
                    'stop':(symbols['U_$USHUTTLEFLAGS_$$_TIMERSTOP'],2),
                    'beep':(symbols['U_$USHUTTLEFLAGS_$$_TIMERBEEP'],2)},
        }[kind]
    trace=[]
    fields={address:(name,width) for name,(address,width) in addresses.items()}
    for key,value in values.items():
        address,width=addresses[key]
        cpu.mem_write(address,value.to_bytes(width,'little'))

    def observe(core,op,address,width,value,_):
        name,wanted=fields[address]
        assert width==wanted,(kind,name,width,wanted)
        reading=op==UC_MEM_READ
        if reading:
            value=int.from_bytes(core.mem_read(address,width),'little')
        trace.append((name,'r' if reading else 'w',width,value))

    for address,width in addresses.values():
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,observe,begin=address,end=address+width-1)
    cpu.emu_start(start|1,end,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC)==end
    return trace


def cases():
    for timer,input_set in itertools.product((0,3,65535),(0,1)):
        yield 'Ready',{'timer':timer,'input':input_set<<15}
    for lidar,flags in itertools.product((0,1,65535),(0,0xff55aa66)):
        yield 'Lidar',{'lidar':lidar,'flags':flags}
    for turn,track,stop,beep in itertools.product((0,1),repeat=4):
        yield 'Beep',{'flags':turn<<4,'status':track<<1,'stop':stop,'beep':beep}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    args=parser.parse_args()
    reference=native()
    source,*units=fixtures()
    for profile in ('debug','release'):
        out=WORK/profile
        if not args.reuse:
            with patch.object(existing,'verify_project',return_value={str(source):{}}):
                apc.build(source,units,out,profile,target=TARGET.name)
        image=(out/(source.stem+'.bin')).read_bytes()
        symbols=read_symbols(out/(source.stem+'.symbols.txt'))
        traces=[]
        for kind,values in cases():
            expected=run(reference,None,kind,values)
            observed=run(image,symbols,kind,values)
            if kind=='Beep':
                expected=expected[1::-1]+expected[2:]
            assert observed==expected,(kind,values,observed,expected)
            traces.append(observed)
        print(profile,len(traces),'matching widths, reads and writes',sha(out/(source.stem+'.bin')))


if __name__=='__main__':
    main()
