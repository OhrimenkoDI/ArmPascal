"""Neutral H743 SRAM layout and runtime indexing, without project code or a device."""
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tmp/testdeps')]
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7
import apc
from compat.targets import get_target
from emulator_version import engine_info

WORK=ROOT/'build/edf-1521'
TARGET=get_target('STM32H743VI')
NAME='RingMemory'
MARKER=0x600D1511
PROGRAM="""program RingMemory;
type TRow=array[0..LAST] of Byte;
     TGroup=array[0..3] of TRow;
var Scratch:array[0..511] of Byte; section '.apc.sram_axi';
var Rows:TGroup; section '.apc.sram_axi';
var Results:array[0..1] of DWord;
    K:Byte;
begin
  Results[0]:=SizeOf(TGroup);
  Scratch[0]:=71;
  Scratch[511]:=83;
  for K:=0 to 3 do begin
    Rows[K][0]:=K+12;
    Rows[K][LAST]:=K+20;
  end;
  Results[1]:=$600D1511;
  while True do;
end.
"""


def verify(out, width, info):
    binary=(out/(NAME+'.bin')).read_bytes()
    assert hashlib.sha256(binary).hexdigest()==info['sha256']
    symbols={parts[2]:int(parts[0],16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
             if len(parts:=line.split())==3}

    def address(name):
        item,=[v for k,v in symbols.items() if k.endswith('$$_'+name)]
        return item

    scratch,rows,results=map(address,('SCRATCH','ROWS','RESULTS'))
    marker=results+4
    start,stop=symbols['__apc_axi_start'],symbols['__apc_axi_end']
    assert start%32==scratch%32==rows%32==0 and stop-start==512+4*width
    ranges=sorted([(rows,rows+4*width),(scratch,scratch+512)])
    assert ranges[0][0]==start and ranges[0][1]==ranges[1][0] and ranges[1][1]==stop
    assert TARGET.ram_base<=symbols['_edata']<=start<stop<=symbols['_bss_start']<=marker
    assert stop<=TARGET.ram_base+info['staticRamBytes']<=TARGET.ram_base+TARGET.ram_bytes
    stats=json.loads((out/'build-statistics.json').read_bytes())
    section,=[s for s in stats['sections'] if s['name']=='.apc.sram_axi']
    assert not section['loaded'] and section['bytes']==stop-start and section['address']==start
    sizes={v['address']:v['bytes'] for v in stats['variables']}
    assert sizes[scratch]==512
    if rows in sizes:
        assert sizes[rows]==4*width
    listing=(out/(NAME+'.disasm.txt')).read_text()
    body=listing.split('<main>:\n',1)[1].split('\n\n',1)[0]
    byte_sites=re.findall(r'(?m)^\s*([0-9a-f]+):.*\bstrb(?:\.w)?\s',body)
    assert len(byte_sites)>=4,body
    assert len(re.findall(r'\bmul(?:\.w)?\s',body))>=2,body
    assert len(re.findall(rf'\bmov(?:w|\.w)?\s+\w+, #{width}\b',body))>=2,body

    engine=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    engine.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for base,size in ((TARGET.flash_base,TARGET.flash_bytes),(TARGET.ram_base,TARGET.ram_bytes),
                      (0xE000E000,0x2000)):
        engine.mem_map(base,size)
    engine.mem_write(TARGET.flash_base,binary)
    engine.mem_write(start,b'\xa5'*(stop-start))
    sp,reset=struct.unpack_from('<II',binary)
    engine.reg_write(UC_ARM_REG_SP,sp)
    engine.reg_write(UC_ARM_REG_XPSR,1<<24)
    cleared=bytearray(stop-start)
    writes=[]
    finished=[]

    def observe(cpu,op,addr,size,value,_):
        if start<=addr<stop:
            if value==0:
                assert not writes and size==4 and not addr%4
                cleared[addr-start:addr-start+size]=b'\1'*size
            else:
                assert size==1 and addr+size<=stop
                writes.append((addr,value))
        if addr==marker and size==4 and value==MARKER:
            finished.append(True)
            cpu.emu_stop()

    engine.hook_add(UC_HOOK_MEM_WRITE,observe)
    engine.emu_start(reset,0,count=2_000_000)
    assert finished==[True] and all(cleared)
    size_from_pascal,=struct.unpack('<I',engine.mem_read(results,4))
    assert size_from_pascal==4*width
    expected=[(scratch,71),(scratch+511,83)]
    for k in range(4):
        expected.extend([(rows+width*k,12+k),(rows+width*(k+1)-1,20+k)])
    assert writes==expected,(writes,expected)
    image=bytearray(stop-start)
    for addr,val in expected:
        image[addr-start]=val
    assert engine.mem_read(start,stop-start)==image
    return dict(binSha256=info['sha256'],flash=info['flashBytes'],staticRam=info['staticRamBytes'],
                rowBytes=width,ringBytes=size_from_pascal,rowVariableBytes=sizes.get(rows),axiStart=hex(start),axiEndExclusive=hex(stop),
                scratch=hex(scratch),rows=hex(rows),clearedBytes=sum(cleared),strbSites=byte_sites,
                writes=[(hex(a),v) for a,v in writes])


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows={}
    for width in (35200,51200):
        base=WORK/str(width)
        base.mkdir(parents=True,exist_ok=True)
        source=base/(NAME+'.mpas')
        source.write_bytes(PROGRAM.replace('LAST',str(width-1)).replace('\n','\r\n').encode('ascii'))
        for profile in ('debug','release'):
            out=base/profile
            info=apc.build(source,[],out,profile,target=TARGET.name)
            record=verify(out,width,info)
            record['sourceSha256']=hashlib.sha256(source.read_bytes()).hexdigest()
            rows[f'{width}-{profile}']=record
            print(width,profile,record['clearedBytes'],record['writes'])
    for profile in ('debug','release'):
        small,large=[rows[f'{w}-{profile}'] for w in (35200,51200)]
        assert large['staticRam']-small['staticRam']==64000
    # A 512 KiB ring alone exhausts AXI. Account for the peer object and BSS.
    full=WORK/'too-large'
    full.mkdir(exist_ok=True)
    source=full/(NAME+'.mpas')
    source.write_bytes(PROGRAM.replace('LAST','131071').replace('\n','\r\n').encode('ascii'))
    try:
        apc.build(source,[],full/'debug','debug',target=TARGET.name)
    except RuntimeError as err:
        assert 'overflow' in str(err).lower() and 'ram' in str(err).lower(),err
        assert not (full/'debug/build-result.json').exists()
    else:
        raise AssertionError('The oversized ring must fail at link time')
    report=dict(hardwareTested=False,engine=engine_info(),target=TARGET.name,rows=rows,
                rejectedRingBytes=524288)
    (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__=='__main__':
    main()
