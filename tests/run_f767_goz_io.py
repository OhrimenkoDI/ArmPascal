"""Compare complete GOZ-Window W7 traces for the fixed physical I/O cycle."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import random

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC

from run_f767_goz_uart import EXIT, build_machine, read_symbols, store


DTCM = 0x2000F000
GPIO = 0x40020000
NVIC = 0xE000E100
STATUS = (0,1<<19,1<<20,(1<<19)|(1<<20))
INPUTS = (0x6A,0x6F,0x46,0x61,0x59,0x58,0x52,0x45,
          0x44,0x42,0x63,0x62,0x33,0x20,0x10,0x04)
OUTPUTS = (0x19,0x18,0x06,0x05,0x1A,0x13,0x3B,0x03,
           0x4C,0x4A,0x4F,0x4E,0x6E,0x64)


def build_artifact(path):
    meta=json.loads((path/'build-result.json').read_bytes())
    name=Path(meta['elf']).stem
    image=(path/(name+'.bin')).read_bytes()
    assert hashlib.sha256(image).hexdigest()==meta['sha256']
    symbols=read_symbols(path/(name+'.symbols.txt'))
    assert meta['target']=='STM32F767ZI'
    return meta,image,symbols


def execute(artifact, seed, changing=False):
    _,image,symbols=artifact
    cpu=build_machine(image,symbols)
    rnd=random.Random(seed)
    force=STATUS[seed%len(STATUS)]
    memory={DTCM:rnd.getrandbits(32)&~STATUS[-1] | force,
            DTCM+0x34:rnd.getrandbits(32), DTCM+0x38:rnd.getrandbits(32)}
    for ofs in range(4,36,4):
        memory[DTCM+ofs]=rnd.getrandbits(32)
    for port in range(7):
        memory[GPIO+0x10+0x400*port]=rnd.getrandbits(16)
        memory[GPIO+0x14+0x400*port]=rnd.getrandbits(16)
    for address,value in memory.items():
        store(cpu,address,value)
    events=[]
    count=0

    def trace(core,operation,address,width,value,_):
        writing=operation==UC_MEM_WRITE
        assert width in (2,4),(address,width)
        if not writing:
            if changing and GPIO<=address<GPIO+0x2000 and address&0x3ff==0x10:
                store(core,address,rnd.getrandbits(16))
            value=int.from_bytes(core.mem_read(address,width),'little')
        events.append((writing,address,width,value))

    def instruction(core,address,width,_):
        nonlocal count
        count+=1
        if width==4:
            op=bytes(core.mem_read(address,4))
            if op in (bytes.fromhex('bff34f8f'),bytes.fromhex('bff36f8f')):
                events.append((op.hex(),))

    cpu.hook_add(UC_HOOK_CODE,instruction)
    for start,length in ((DTCM,0xF0),(GPIO,0x1C00),(NVIC,0x100)):
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,trace,begin=start,end=start+length-1)
    cpu.emu_start(symbols['UPERF_$$_SETGETINOUT']|1,EXIT,count=30000)
    assert cpu.reg_read(UC_ARM_REG_PC)==EXIT

    def value(address,width=4):
        return int.from_bytes(cpu.mem_read(address,width),'little')

    inp=0
    gpio_reads=[e for e in events if len(e)==4 and not e[0] and GPIO<=e[1]<GPIO+0x1C00 and
                e[1]&0x3ff==0x10]
    assert len(gpio_reads)==16
    for bit,(event,pin) in enumerate(zip(gpio_reads,INPUTS)):
        _,addr,width,current=event
        assert width==4 and addr==(GPIO+0x10+(pin>>4)*0x400),event
        inp|=((current>>(pin&15))&1)<<bit
    inp|=(memory[DTCM+0x38]&0xffff)<<16
    inmask=memory[DTCM+0x0C] if force & (1<<19) else 0
    outmask=memory[DTCM+0x1C] if force & (1<<20) else 0
    out=(memory[DTCM+0x18]&~outmask)|(memory[DTCM+0x20]&outmask)
    assert value(DTCM+4)==inp
    assert value(DTCM+8)==(inp&~inmask)|(memory[DTCM+0x10]&inmask)
    assert value(DTCM+0x14)==out
    assert value(DTCM+0x34,2)==out>>16
    assert value(DTCM+0x36,2)==memory[DTCM+0x34]>>16
    output_writes=[e for e in events if len(e)==4 and e[0] and GPIO<=e[1]<GPIO+0x1C00]
    assert len(output_writes)==len(OUTPUTS)
    for index,(event,pin) in enumerate(zip(output_writes,OUTPUTS)):
        _,address,width,current=event
        assert width==4 and address==GPIO+0x14+(pin>>4)*0x400
        assert (current>>(pin&15))&1==(out>>index)&1
    return events,count


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before',type=Path)
    parser.add_argument('after',type=Path)
    args=parser.parse_args()
    base,candidate=map(build_artifact,(args.before,args.after))
    counts=[]
    scenarios=list(itertools.product(range(128),(False,True)))
    for seed,changing in scenarios:
        expected,before=execute(base,seed,changing)
        actual,after=execute(candidate,seed,changing)
        if actual!=expected:
            difference=next(((i,x,y) for i,(x,y) in enumerate(zip(actual,expected)) if x!=y),
                            (len(actual),len(expected)))
            raise AssertionError((seed,changing,difference))
        counts.append((before,after))
    print(json.dumps({'profile':candidate[0]['profile'],'paths':len(scenarios),'eventsPerPath':len(expected),
                      'beforeBytes':base[0]['flashBytes'],'afterBytes':candidate[0]['flashBytes'],
                      'sha256':candidate[0]['sha256'],'instructions':[list(pair) for pair in sorted(set(counts))]}))


if __name__=='__main__':
    main()
