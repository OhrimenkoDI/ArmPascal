"""Verify imported camera flag writes in a module with bounded WITH and LABEL."""
import argparse
import itertools
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC

import apc
from audit_shuttle_mainvar import TARGET
from compat import goz_shuttle_dtcm
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, load, read_symbols, store
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-shuttle-ether-labels'
BLOCKS = {
    'FRONT':(0x08012B64,0x08012B6E,(0x08012BE0,)),
    'BACK':(0x08012B9C,0x08012BA6,(0x08012BF0,)),
}
SOURCES = {
    'ShuttleEtherLabelProbe': """program ShuttleEtherLabelProbe;
uses uDriver;
type TMainBlock=record Words:array[0..264] of DWord; end;
var MainBlock:TMainBlock; absolute 0x2000F000;
begin
  InitConnection;
  JumpProcedure;
  ProbeFront;
  ProbeBack;
  while true do;
end.
""",
    'uPerf': """unit uPerf;
interface
var
  AllBits:DWord;
  sCamFrontMAKisOk:sbit at AllBits.6;
  sCamBackMAKisOk:sbit at AllBits.7;
implementation
end.
""",
    'uDriver': """unit uDriver;
interface
uses uPerf;
procedure InitConnection;
procedure JumpProcedure;
procedure ProbeFront;
procedure ProbeBack;
implementation
type TConnection=record State:DWord; end;
var Connection:TConnection;
procedure InitConnection;
begin
  with Connection do begin State:=0; end;
end;
procedure JumpProcedure;
label Jump_Err;
begin
  goto Jump_Err;
  Connection.State:=99;
Jump_Err:
  Connection.State:=1;
end;
procedure ProbeFront;
begin sCamFrontMAKisOk:=1; end;
procedure ProbeBack;
begin sCamBackMAKisOk:=1; end;
end.
""",
}


def fixtures():
    inputs=WORK/'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    paths=[]
    for name,source in SOURCES.items():
        path=inputs/(name+'.mpas')
        path.write_bytes(source.replace('\n','\r\n').encode('ascii'))
        paths.append(path)
    return paths


def run(image,symbols,kind,value):
    cpu=build_machine(image,symbols)
    if symbols is None:
        start, stop, _=BLOCKS[kind]
        flags=0x20000000
    else:
        start=symbols['UDRIVER_$$_PROBE'+kind]
        stop=EXIT
        flags=symbols['U_$UPERF_$$_ALLBITS']
    store(cpu,flags,value)
    trace=[]

    def memory(core,access,address,width,new,_):
        assert address==flags and width==4
        trace.append(('read',load(core,flags)) if access==UC_MEM_READ else ('write',new))

    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=flags,end=flags+3)
    cpu.emu_start(start|1,stop,count=200)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop
    return trace,load(cpu,flags)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    args=parser.parse_args()
    reference=native(BLOCKS)
    source,*units=fixtures()
    for profile in ('debug','release'):
        out=WORK/profile
        if not args.reuse:
            with patch.object(goz_shuttle_dtcm,'verify_project',return_value=str(source)):
                apc.build(source,units,out,profile,target=TARGET.name,dtcm_layout='goz-shuttle')
        binary=out/(source.stem+'.bin')
        image=binary.read_bytes()
        symbols=read_symbols(out/(source.stem+'.symbols.txt'))
        jump=build_machine(image,symbols)
        connection=symbols['U_$UDRIVER_$$_CONNECTION']
        stores=[]
        jump.hook_add(UC_HOOK_MEM_WRITE,lambda _cpu,_access,_address,_width,value,_:stores.append(value),
                      begin=connection,end=connection+3)
        jump.emu_start(symbols['UDRIVER_$$_JUMPPROCEDURE']|1,EXIT,count=300)
        assert jump.reg_read(UC_ARM_REG_PC)==EXIT and stores==[1]
        total=0
        for kind,value in itertools.product(BLOCKS,(0,64,128,255,0xffffffff,0xaaee3088)):
            expected=value|(64 if kind=='FRONT' else 128)
            trace,actual=run(reference,None,kind,value)
            assert trace==[('read',value),('write',expected)] and actual==expected
            candidate=run(image,symbols,kind,value)
            assert candidate==(trace,actual),(kind,value,candidate,trace,actual)
            total+=1
        print(profile,total,'matching 32-bit read and write traces',sha(binary))


if __name__=='__main__':
    main()
