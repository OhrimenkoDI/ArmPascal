"""Check volatile RAM and USB FIFO accesses against a bounded H743 trace."""

import json
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_R0

import apc
from compat.targets import get_target
from run_f767_goz_uart import read_symbols
from run_h7_var_string_expressions import FLASH, OLD_RAM, call, listing_code, machine


NAME='VolatileFIFOProbe'
WORK=apc.ROOT/'build/h7-volatile-fifo'
FIFO, DEMCR, CTRL, COUNT, LOCK = 0x40081000, 0xE000EDFC, 0xE0001000, 0xE0001004, 0xE0001FB0
CASES=(0,1,3,4,5,8,31,64,2047)
DIGEST='06d5d3337a903b0c766386c20c22446910b9cc67a41baa122748ccb8e70b3779'

SOURCE='''program VolatileFIFOProbe;
const USBBase = 0x40080000;
var Sink : DWord; volatile;
    DebugControl : DWord; absolute 0xE000EDFC; volatile; sfr;
    TraceControl : DWord; absolute 0xE0001000; volatile; sfr;
    CycleCount : DWord; absolute 0xE0001004; volatile; sfr; far;
    TraceLock : DWord; absolute 0xE0001FB0; volatile; sfr;
    Number : Word;

function ReadFIFO(Offset: DWord): DWord;
var P: ^DWord;
begin
  P:=^DWord(USBBase+Offset);
  Result:=P^;
end;

procedure Drain(ByteCount: Word);
var Index: Word;
begin
  Index:=0;
  while Index<ByteCount do begin
    Sink:=ReadFIFO(0x1000);
    Index:=Index+4;
  end;
end;

function ReadTwice: DWord;
begin
  Result:=Sink xor Sink;
end;

function EnableCount: DWord;
begin
  DebugControl:=DebugControl or $01000000;
  TraceLock:=$C5ACCE55;
  TraceControl:=TraceControl or 1;
  Result:=CycleCount;
end;

begin
  Drain(Number);
  System.PLongWord($24001200)^:=ReadTwice;
  System.PLongWord($24001204)^:=EnableCount;
  while true do;
end.
'''


def append_maps(cpu):
    cpu.mem_map(0x40080000,0x2000)
    cpu.mem_map(0xE0001000,0x1000)


def put(cpu,address,value):
    cpu.mem_write(address,struct.pack('<I',value))


def drain(cpu,stack,entry,sink):
    result=[]
    records=[]
    values=[]

    def fifo(machine,_op,address,size,_value,_context):
        assert address==FIFO and size==4 and values
        value=values.pop(0)
        put(machine,address,value)
        records.append(('r',size,value))

    def store(_machine,_op,address,size,value,_context):
        assert address==sink and size==4
        records.append(('w',size,value))

    a=cpu.hook_add(UC_HOOK_MEM_READ,fifo,begin=FIFO,end=FIFO+3)
    b=cpu.hook_add(UC_HOOK_MEM_WRITE,store,begin=sink,end=sink+3)
    for count in CASES:
        records.clear()
        expected=[0x12345600+i for i in range((count+3)//4)]
        values[:]=expected
        put(cpu,sink,0xDEAFC0DE)
        call(cpu,stack,entry,count)
        assert not values
        assert records==[(op,4,value) for value in expected for op in ('r','w')]
        assert bytes(cpu.mem_read(sink,4))==struct.pack('<I',expected[-1] if expected else 0xDEAFC0DE)
        result.append(len(records))
    cpu.hook_del(a)
    cpu.hook_del(b)
    return result


def debug_trace(cpu,stack,entry,cycle):
    expected=[('r',DEMCR,4,0x300),('w',DEMCR,4,0x01000300),
              ('w',LOCK,4,0xC5ACCE55),('r',CTRL,4,0x40000000),
              ('w',CTRL,4,0x40000001),('r',COUNT,4,0x56789ABC)]
    actual=[]
    def hook(machine,access,address,size,value,_context):
        read=access==UC_MEM_READ
        if read:
            value,=struct.unpack('<I',machine.mem_read(address,size))
        actual.append(('r' if read else 'w',address,size,value))
    put(cpu,DEMCR,0x300)
    put(cpu,CTRL,0x40000000)
    put(cpu,COUNT,0x56789ABC)
    handles=[cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,hook,begin=a,end=a+3)
             for a in (DEMCR,LOCK,CTRL,COUNT)]
    call(cpu,stack,entry)
    if cycle:
        call(cpu,stack,cycle)
    assert actual==expected,actual
    assert cpu.reg_read(UC_ARM_REG_R0)==0x56789ABC
    for handle in handles:
        cpu.hook_del(handle)


def archived():
    cpu=machine(0x200000,OLD_RAM,0x80000)
    append_maps(cpu)
    stack=OLD_RAM+0x70000
    end,read=0x0800BD48,0x08005800
    for start,stop in ((end,0x0800BD70),(read,0x0800580C),(0x0800EB98,0x0800EBD8),(0x0800EC54,0x0800EC5C)):
        cpu.mem_write(start,listing_code('RFGrountH743',DIGEST,start,stop))
    put(cpu,0x0800580C,0x40080000)
    put(cpu,0x0800BD70,0x20002018)
    pool=(0x20001F98,DEMCR,DEMCR,0xC5ACCE55,LOCK,CTRL,CTRL,0xE000E010,399999,0xE000E014,0xE000E018)
    cpu.mem_write(0x0800EBD8,struct.pack('<11I',*pool))
    put(cpu,0x0800EC5C,COUNT)
    trace=drain(cpu,stack,end,0x20002018)
    debug_trace(cpu,stack,0x0800EB98,0x0800EC54)
    return trace


def observe(out,target,expected):
    cpu=machine(target.flash_bytes,target.ram_base,target.ram_bytes)
    append_maps(cpu)
    binary=(out/(NAME+'.bin')).read_bytes()
    cpu.mem_write(FLASH,binary)
    stack,=struct.unpack_from('<I',binary)
    symbols=read_symbols(out/(NAME+'.symbols.txt'))
    sink,=(a for name,a in symbols.items() if name.endswith('_$$_SINK'))
    entry,=(a for name,a in symbols.items() if '_$$_DRAIN$' in name)
    core,=(a for name,a in symbols.items() if '_$$_ENABLECOUNT' in name)
    twice,=(a for name,a in symbols.items() if '_$$_READTWICE' in name)
    assert drain(cpu,stack,entry,sink)==expected
    debug_trace(cpu,stack,core,None)
    values=[0x01234567,0x89ABCDEF]
    def hook(machine,_op,address,size,_value,_context):
        assert address==sink and size==4 and values
        put(machine,address,values.pop(0))
    cpu.hook_add(UC_HOOK_MEM_READ,hook,begin=sink,end=sink+3)
    call(cpu,stack,twice)
    assert not values and cpu.reg_read(UC_ARM_REG_R0)==0x88888888


def main():
    expected=archived()
    WORK.mkdir(parents=True,exist_ok=True)
    source=WORK/(NAME+'.mpas')
    source.write_bytes(SOURCE.replace('\n','\r\n').encode('ascii'))
    results={}
    for name in ('STM32H743VI','STM32H723ZG'):
        for profile in ('debug','release'):
            out=WORK/name/profile
            result=apc.build(source,[],out,profile,target=name)
            observe(out,get_target(name),expected)
            results[name+'/'+profile]={'fifoCases':len(CASES),'fifoAndStoreEvents':sum(expected),
                                       'sha256':result['sha256']}
            print(name,profile,'FIFO, DWT and repeated volatile reads match',flush=True)
    (WORK/'results.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
