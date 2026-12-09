"""Compare sbit to Integer argument passing and stored telemetry data on F767."""
import argparse
import itertools

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

import apc
from audit_shuttle_mainvar import PROJECT, TARGET
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, read_symbols, store
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-shuttle-integer-bit-actual'
INPUT = 0x2000F008
NATIVE_PW_DATA = 0x2000ED80
NATIVE_PROC = 0x08007FE4
BLOCKS = {
    'callers':(0x0800E2B0,0x0800E2D0,(0x0800E418,0x0800E41C)),
    'callee':(NATIVE_PROC,0x0800800C,(0x0800800C,0x08008010)),
}
SOURCE = """program ShuttleBitIntegerProbe;
uses uPowerGraphUDP, uFlags;
procedure Probe;
begin
  PGAddDATA(23,ixFlagLeft);
  PGAddDATA(24,ixFlagRight);
end;
begin
  Probe;
  while true do;
end.
"""
FLAGS = """unit uFlags;
interface
var
  InpProg:DWord; absolute 0x2000F008;
  ixFlagLeft:sbit at InpProg.7;
  ixFlagRight:sbit at InpProg.8;
implementation
end.
"""


def fixtures():
    original = PROJECT / 'Libs/uPowerGraphUDP.mpas'
    source = original.read_bytes().decode('cp1251')
    start = source.index('procedure PGAddDATA',source.index('implementation'))
    stop = source.index('\r\nend;',start)+len('\r\nend;')
    body = '\n'.join(line.partition('//')[0].rstrip() for line in source[start:stop].splitlines())
    provider = """unit uPowerGraphUDP;
interface
procedure PGAddDATA(n:byte;di:integer);
implementation
type tPWData=record
  head:array[0..3] of Byte;
  Mask:DWord;
  ardata:array[0..31] of Integer;
end;
var PWData:tPWData;
@BODY@
end.
""".replace('@BODY@',body)
    inputs = WORK/'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    paths = []
    for name,text in (('ShuttleBitIntegerProbe',SOURCE),('uFlags',FLAGS),('uPowerGraphUDP',provider)):
        path=inputs/(name+'.mpas')
        path.write_bytes(text.replace('\n','\r\n').encode('ascii'))
        paths.append(path)
    return paths


def run(image,symbols,flags,initial):
    cpu=build_machine(image,symbols)
    if symbols is None:
        start, stop, _=BLOCKS['callers']
        procedure=NATIVE_PROC
        base=NATIVE_PW_DATA
    else:
        start=symbols['P$SHUTTLEBITINTEGERPROBE_$$_PROBE']
        stop=EXIT
        procedure=symbols['UPOWERGRAPHUDP_$$_PGADDDATA$BYTE$SMALLINT']
        base=symbols['U_$UPOWERGRAPHUDP_$$_PWDATA']
    store(cpu,INPUT,flags)
    cpu.mem_write(base,initial)
    calls, events = [], []

    def memory(core,access,address,width,value,_):
        direction='read' if access==UC_MEM_READ else 'write'
        relative='input' if address==INPUT else address-base
        if access==UC_MEM_READ:
            value=int.from_bytes(core.mem_read(address,width),'little')
        events.append((direction,relative,width,value))

    def capture(core,_address,_width,_user):
        calls.append((core.reg_read(UC_ARM_REG_R0),core.reg_read(UC_ARM_REG_R1)))

    cpu.hook_add(UC_HOOK_CODE,capture,begin=procedure,end=procedure)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=INPUT,end=INPUT+3)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=base,end=base+71)
    cpu.emu_start(start|1,stop,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop
    return calls,events,bytes(cpu.mem_read(base,72))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    args=parser.parse_args()
    reference=native(BLOCKS)
    source,*units=fixtures()
    for profile in ('debug','release'):
        out=WORK/profile
        if not args.reuse:
            apc.build(source,units,out,profile,target=TARGET.name)
        binary=out/(source.stem+'.bin')
        image=binary.read_bytes()
        symbols=read_symbols(out/(source.stem+'.symbols.txt'))
        total=0
        for left,right,mask in itertools.product((0,1),(0,1),(0,0x13ffffff,0xffffffff,0x80000000)):
            flags=(0x1344a023&~0x180)|(left<<7)|(right<<8)
            initial=bytes(range(4))+mask.to_bytes(4,'little')+bytes(range(64))
            want=bytearray(initial)
            want[4:8]=(mask | (3<<22)).to_bytes(4,'little')
            want[52:54]=left.to_bytes(2,'little')
            want[54:56]=right.to_bytes(2,'little')
            archived=run(reference,None,flags,initial)
            assert archived[0]==[(23,left),(24,right)] and archived[2]==want
            candidate=run(image,symbols,flags,initial)
            assert candidate==archived, (flags,mask,candidate,archived)
            total+=1
        print(profile,total,'matching arguments, mask, and 16-bit payload writes',sha(binary))


if __name__=='__main__':
    main()
