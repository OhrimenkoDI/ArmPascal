"""Compare GOZ-Shuttle's indexed record operands and compound bit tests."""
import argparse
import itertools
from unittest.mock import patch

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC

import apc
from audit_shuttle_mainvar import declarations_and_layout, flatten, TARGET
from compat import goz_shuttle_dtcm, goz_window_compile_with
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, load, read_symbols, store
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-shuttle-array-bits'
ARRAY_FIRST, ARRAY_SECOND, STATE = 0x2000F10C, 0x2000F110, 0x2000F0C0
ARCHIVE_FLAGS = 0x2000E9EC
NATIVE_STOPS = (0x080108AA, 0x080108CA)
BLOCKS = {
    'ARRAY': (0x08010756, 0x080107D8, (0x080109B0,0x080109B4,0x080109B8)),
    'FLAGS': (0x0801088E, 0x080108CE, (0x080109B4,0x080109A0)),
}
SOURCE = """program ShuttleArrayBitProbe;
uses uShuttleData;
var
  AllFlags:DWord;
  boTake:sbit at AllFlags.0;
  boPut:sbit at AllFlags.1;
  boLeft:sbit at AllFlags.2;
  boRight:sbit at AllFlags.3;
  boOut:sbit at AllFlags.4;

procedure ProbeArray;
begin
  boTake := MainVar.ProgramLine.ArLongint[1]=0;
  boPut := MainVar.ProgramLine.ArLongint[1]=1;
  boLeft := MainVar.ProgramLine.ArLongint[2]=0;
  boRight := MainVar.ProgramLine.ArLongint[2]=1;
  boOut := MainVar.ProgramLine.ArLongint[2]=5;
end;

procedure ProbeFlags;
begin
  if boPut and boOut then begin MainVar.StateLo:=5; exit end;
  if boTake and boOut then begin MainVar.StateLo:=5; exit end;
end;

begin
  ProbeArray;
  ProbeFlags;
  while true do;
end.
"""


def fixtures():
    inputs = WORK / 'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    declaration, shape = declarations_and_layout()
    layout = {name.casefold(): (offset,width) for name,offset,width in flatten(shape[2])}
    assert layout['.programline.arlongint[1]']==(268,4)
    assert layout['.programline.arlongint[2]']==(272,4)
    assert layout['.statelo']==(192,4)
    data = f'unit uShuttleData;\ninterface\n{declaration}\nvar MainVar:tMainVar; absolute 0x2000F000;\nimplementation end.\n'
    paths = []
    for name, source in (('ShuttleArrayBitProbe',SOURCE),('uShuttleData',data)):
        file = inputs/(name+'.mpas')
        file.write_bytes(source.replace('\n','\r\n').encode('ascii'))
        paths.append(file)
    return paths


def run(image,symbols,kind,values):
    cpu = build_machine(image,symbols)
    if symbols is None:
        start, stop, _ = BLOCKS[kind]
        flags = ARCHIVE_FLAGS
    else:
        start = symbols['P$SHUTTLEARRAYBITPROBE_$$_PROBE'+kind]
        stop = EXIT
        flags = symbols['U_$P$SHUTTLEARRAYBITPROBE_$$_ALLFLAGS']
    fields = {'first':ARRAY_FIRST, 'second':ARRAY_SECOND, 'flags':flags, 'state':STATE}
    by_address = {address:name for name,address in fields.items()}
    for name,address in fields.items():
        store(cpu,address,values.get(name,0))
    events = []

    def memory(core,access,address,width,value,_):
        assert width==4, (address,width)
        if access==UC_MEM_READ:
            events.append((by_address[address],'read',load(core,address)))
        else:
            events.append((by_address[address],'write',value))

    for address in fields.values():
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory,begin=address,end=address+3)
    branch_exits = NATIVE_STOPS if symbols is None and kind=='FLAGS' else ()
    for address in branch_exits:
        cpu.hook_add(UC_HOOK_CODE,lambda core,*_:core.emu_stop(),begin=address,end=address)
    cpu.emu_start(start|1,stop,count=2000)
    assert cpu.reg_read(UC_ARM_REG_PC) in (stop,*branch_exits)
    return load(cpu,flags),load(cpu,STATE),events


def cases():
    codes = (0,1,2,5,0x7fffffff,0x80000000,0xffffffff)
    for first,second,old in itertools.product(codes,codes,(0x1122330F,0xa5cc5af0)):
        values = {'first':first,'second':second,'flags':old}
        encoded = int(first==0) | (int(first==1)<<1) | (int(second==0)<<2)
        encoded |= (int(second==1)<<3) | (int(second==5)<<4)
        yield 'ARRAY',values,((old & ~31)|encoded,0)
    for put,take,out in itertools.product((0,1),repeat=3):
        flags = 0xaa0000c4 | (out<<4) | (put<<1) | take
        yield 'FLAGS',{'flags':flags,'state':160}, (flags,5 if out and (put or take) else 160)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    source, data = fixtures()
    reference = native(BLOCKS)
    for profile in ('debug','release'):
        out = WORK/profile
        if not args.reuse:
            with patch.object(goz_window_compile_with,'verify_project',return_value={str(source):{}}), patch.object(
                    goz_shuttle_dtcm,'verify_project',return_value=str(data)):
                apc.build(source,[data],out,profile,target=TARGET.name,dtcm_layout='goz-shuttle')
        binary = out/(source.stem+'.bin')
        image = binary.read_bytes()
        symbols = read_symbols(out/(source.stem+'.symbols.txt'))
        total = 0
        for kind, seed, expected in cases():
            archived = run(reference,None,kind,seed)
            assert archived[:2]==expected, (kind,seed,archived,expected)
            candidate = run(image,symbols,kind,seed)
            assert candidate==archived, (kind,seed,candidate,archived)
            total += 1
        print(profile,total,'matching indexed reads and bit decisions',sha(binary))


if __name__=='__main__':
    main()
