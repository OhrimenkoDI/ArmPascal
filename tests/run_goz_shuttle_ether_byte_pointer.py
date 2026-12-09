"""Compare a GOZ-Shuttle binary send buffer store with mPARM Thumb code."""
import argparse
import itertools

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0

import apc
from audit_shuttle_mainvar import TARGET
from compat.corpus import sha
from run_f767_goz_uart import EXIT, build_machine, read_symbols, store
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-shuttle-ether-byte-pointer'
REC, PAYLOAD = 0x20006000, 0x20006400
SOURCE = """program ShuttleEtherByteProbe;
type TSendRec=record
  Head:string[7];
  Addr:^Byte;
  Count:DWord;
end;
var
  SendUDPBuf:array[6000] of Char;
  Cou:Word;
  Rec:TSendRec;
procedure CopyOne(var SendRec:TSendRec);
begin SendUDPBuf[Cou]:=SendRec.Addr^; end;
begin
  CopyOne(Rec);
  while true do;
end.
"""


def fixture():
    inputs = WORK/'inputs'
    inputs.mkdir(parents=True,exist_ok=True)
    file=inputs/'ShuttleEtherByteProbe.mpas'
    file.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    return file


def run(image,symbols,offset,byte):
    cpu=build_machine(image,symbols)
    if symbols is None:
        start, stop = 0x080014BE, 0x080014D0
        buffer,cou = 0x2000BBFC,0x2000D376
    else:
        start, = (value for label,value in symbols.items() if '_$$_COPYONE$' in label)
        stop=EXIT
        buffer = symbols['U_$P$SHUTTLEETHERBYTEPROBE_$$_SENDUDPBUF']
        cou = symbols['U_$P$SHUTTLEETHERBYTEPROBE_$$_COU']
    store(cpu,REC+8,PAYLOAD)
    cpu.reg_write(UC_ARM_REG_R0,REC)
    cpu.mem_write(cou,offset.to_bytes(2,'little'))
    cpu.mem_write(PAYLOAD-1,bytes((0x8e,byte,0x77)))
    initial=bytes((index*13+1)&255 for index in range(6003))
    cpu.mem_write(buffer-1,initial)
    watched = {cou:'index',REC+8:'pointer',PAYLOAD:'payload',buffer+offset:'destination'}
    widths = {'index':2,'pointer':4,'payload':1,'destination':1}
    trace = []

    def memory(core,access,address,width,value,_):
        what=watched[address]
        assert width==widths[what], (what,width)
        if access==UC_MEM_READ:
            value=int.from_bytes(core.mem_read(address,width),'little')
        trace.append((what,'read' if access==UC_MEM_READ else 'write',value))

    for address,size in ((cou,2),(REC,16),(PAYLOAD-1,3),(buffer-1,6003)):
        cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,memory,begin=address,end=address+size-1)
    cpu.emu_start(start|1,stop,count=200)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop
    after=bytes(cpu.mem_read(buffer-1,6003))
    assert after==initial[:offset+1]+bytes((byte,))+initial[offset+2:]
    return trace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse',action='store_true')
    args=parser.parse_args()
    file=fixture()
    old=native({'copy':(0x080014BE,0x080014D0,(0x08001608,0x08001610))})
    offsets=(0,1,5999,6000)
    for profile in ('debug','release'):
        out=WORK/profile
        if not args.reuse:
            apc.build(file,[],out,profile,target=TARGET.name)
        binary=out/(file.stem+'.bin')
        image=binary.read_bytes()
        symbols=read_symbols(out/(file.stem+'.symbols.txt'))
        observed_orders=set()
        for offset,byte in itertools.product(offsets,range(256)):
            saved=run(old,None,offset,byte)
            candidate=run(image,symbols,offset,byte)
            assert saved[-1]==candidate[-1]==('destination','write',byte)
            assert [name for name,_,_ in saved]==['index','pointer','payload','destination']
            assert candidate==[saved[1],saved[0],*saved[2:]], (offset,byte,saved,candidate)
            observed_orders.add(tuple(name for name,_,_ in candidate))
        print(profile,len(offsets)*256,'matching stores with byte neighbors preserved',observed_orders,sha(binary))


if __name__=='__main__':
    main()
