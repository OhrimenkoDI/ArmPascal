"""Compare GOZ-Shuttle window types and GOZ-G2T Boolean casts with mPARM."""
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


WORK = apc.ROOT / 'build/f767-public-byte-boolean-bits'
STATUS = 0x2000F000
WINDOW_BLOBS = {
    'LEFT':(0x08010A88,0x08010AB0,(0x08010CD0,0x08010CD4)),
    'RIGHT':(0x08010AB0,0x08010AD8,(0x08010CD0,0x08010CD4)),
}
CALLS = {'LEFT':0x08010AA6, 'RIGHT':0x08010ACE}
CAST_BLOBS = {
    'CLEAR':(0x08018D36,0x08018D40,(0x08018D5C,)),
    'SET':(0x08004AA0,0x08004AAA,(0x08004BE0,)),
}
G2T_LISTING = apc.ROOT/'legacy-snapshots/listings-20261207/GOZ-G2T/G2T.lst'
G2T_LISTING_SHA = '9cebe94e59c60c73b8033037ae415f4adb9d91f30dd24c7f29d828693bed2031'
SOURCES = {
    'WindowBitProbe': """program WindowBitProbe;
uses uWindowData,uCastBits;
var AllFlags:DWord; Message:Byte;
    boLeft:sbit at AllFlags.2;
    boRight:sbit at AllFlags.3;

function ProbeLeft:Byte;
begin
  Result:=0;
  if boLeft and (FieldWindow.FieldWinType=tpWinG3DR) then Result:=67;
end;
function ProbeRight:Byte;
begin
  Result:=0;
  if boRight and (FieldWindow.FieldWinType=tpWinG3DL) then Result:=68;
end;

begin
  Message:=ProbeLeft;
  Message:=ProbeRight;
  ProbeClear;
  ProbeSet;
  while true do;
end.
""",
    'uWindowData': """unit uWindowData;
interface
const tpWinG3DL=6; tpWinG3DR=7;
type TFieldWindow=record FieldWinType:Byte; Adjacent:Word; end;
var FieldWindow:TFieldWindow;
implementation end.
""",
    'uCastBits': """unit uCastBits;
interface
var
  MainStatus:DWord; absolute 0x2000F000;
  sHiPosition:sbit at MainStatus.4;
procedure ProbeClear;
procedure ProbeSet;
implementation
procedure ProbeClear;
begin sHiPosition:=Boolean(0); end;
procedure ProbeSet;
begin sHiPosition:=Boolean(1); end;
end.
""",
}


def fixtures():
    inputs = WORK/'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    paths = []
    for name,source in SOURCES.items():
        path = inputs/(name+'.mpas')
        path.write_bytes(source.replace('\n','\r\n').encode('ascii'))
        paths.append(path)
    return paths


def run_window(image,symbols,kind,window,flags):
    cpu = build_machine(image,symbols)
    if symbols is None:
        start, stop, _ = WINDOW_BLOBS[kind]
        field_addr, flags_addr = 0x2000EA00,0x2000E9EC
        call = CALLS[kind]
        cpu.hook_add(UC_HOOK_CODE,lambda core,*_:core.emu_stop(),begin=call,end=call)
    else:
        start = symbols['P$WINDOWBITPROBE_$$_PROBE'+kind+'$$BYTE']
        stop = EXIT
        field_addr=symbols['U_$UWINDOWDATA_$$_FIELDWINDOW']
        flags_addr=symbols['U_$P$WINDOWBITPROBE_$$_ALLFLAGS']
    cpu.mem_write(field_addr,bytes((window,0x72,0x1a,0xff)))
    store(cpu,flags_addr,flags)
    reads = []

    def memory(core,access,address,width,value,_):
        assert access==UC_MEM_READ
        assert (address,width) in ((field_addr,1),(flags_addr,4))
        value=int.from_bytes(core.mem_read(address,width),'little')
        reads.append(('field' if address==field_addr else 'flags',width,value))

    for address,length in ((field_addr,4),(flags_addr,4)):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,memory,begin=address,end=address+length-1)
    cpu.emu_start(start|1,stop,count=2000)
    pc=cpu.reg_read(UC_ARM_REG_PC)
    if symbols is None:
        assert pc in (stop,call)
        message=0 if pc==stop else (cpu.reg_read(UC_ARM_REG_R0)&0xff)
    else:
        assert pc==stop
        message=cpu.reg_read(UC_ARM_REG_R0)&0xff
    return message, reads


def run_cast(image,symbols,kind,flags):
    cpu = build_machine(image,symbols)
    if symbols is None:
        start, stop, _ = CAST_BLOBS[kind]
    else:
        start = symbols['UCASTBITS_$$_PROBE'+kind]
        stop = EXIT
    store(cpu,STATUS,flags)
    trace = []

    def memory(core,access,address,width,value,_):
        assert address==STATUS and width==4
        trace.append(('read',load(core,address)) if access==UC_MEM_READ else ('write',value))

    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=STATUS,end=STATUS+3)
    cpu.emu_start(start|1,stop,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop
    return trace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    args=parser.parse_args()
    window_ref=native(WINDOW_BLOBS)
    cast_ref=native(CAST_BLOBS,listing=G2T_LISTING,checksum=G2T_LISTING_SHA)
    source,*units=fixtures()
    for profile in ('debug','release'):
        out=WORK/profile
        if not args.reuse:
            with patch.object(goz_window_compile_with,'verify_project',return_value={str(source):{}}):
                apc.build(source,units,out,profile,target=TARGET.name)
        binary=out/(source.stem+'.bin')
        image=binary.read_bytes()
        symbols=read_symbols(out/(source.stem+'.symbols.txt'))
        total=0
        for kind, window, active in itertools.product(WINDOW_BLOBS, range(256), (0,1)):
            bit, code, message = (2,7,67) if kind=='LEFT' else (3,6,68)
            flags=(0xAA5500F3&~(1<<bit))|(active<<bit)
            archived, reads=run_window(window_ref,None,kind,window,flags)
            assert archived==(message if active and window==code else 0)
            candidate, trace=run_window(image,symbols,kind,window,flags)
            assert (candidate,trace)==(archived,reads[::-1]), (kind,window,flags,candidate,trace,archived,reads)
            total+=1
        for kind, flags in itertools.product(CAST_BLOBS,(0,16,0x00ff1137,0xffffffff,0xaa55ff00)):
            archived=run_cast(cast_ref,None,kind,flags)
            expected=flags|16 if kind=='SET' else flags&~16
            assert archived==[('read',flags),('write',expected)]
            assert run_cast(image,symbols,kind,flags)==archived
            total+=1
        print(profile,total,'matching branch and bit values',sha(binary))


if __name__=='__main__':
    main()
