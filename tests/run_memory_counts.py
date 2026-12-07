"""DWord-to-Word memcpy counts and exact byte access widths in actual RAM maps."""
import json
import re
import struct
import compare_targets as native
from emulator_version import engine_info
from compat.targets import TARGETS
import apc
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_CODE,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR

ROOT=native.ROOT
WORK=ROOT/'build/memory-count-tests'
COUNTS=[0,1,17,255,256,1024,32768,65535,65536,65537,0x01000007,0xffffffff]
DATA=bytes((i*37+11)&255 for i in range(65535))


def observe(out,target,count,compiler=None):
    name='MemoryCountProbe';effective=count&65535
    if compiler:
        listing=(out/(name+'.lst')).read_text(encoding='cp1251')
        symbols={s:int(a,16) for a,n,s in re.findall(r'^(0x[\dA-Fa-f]+)\s+\[(\d+)\]\s+(\S+)',listing,re.M)}
    else:
        symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
    def find(name):
        addresses=[v for k,v in symbols.items() if k.lower()=='_'+name.lower() or k.lower().endswith('_$$_'+name.lower())]
        assert len(addresses)==1,(name,addresses)
        return addresses[0]
    entry=find('BenchCopy');results=find('Results');src=find('ProbeSource');dst=find('ProbeDestination');length=find('ProbeCount')
    config=native.machine(target,compiler)
    base,size=max(config['ramRegions'],key=lambda item:item[1])
    capacity=min(65535,(size-4352)//2)
    if effective>capacity:return {'count':count,'effectiveCount':effective,'status':'skipped: two buffers exceed reserved target RAM','capacity':capacity}
    source_base=base+2048;dest_base=source_base+capacity+256
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS);cpu.ctl_set_cpu_model(config['cpuModel'])
    for address,length_bytes in config['regions']:cpu.mem_map(address,length_bytes)
    for address,length_bytes in config['ramRegions']:cpu.mem_write(address,b'\xa5'*length_bytes)
    data=(out/(name+'.bin')).read_bytes();cpu.mem_write(config['flashBase'],data)
    cpu.mem_protect(config['flashBase'],config['regions'][0][1],UC_PROT_READ|UC_PROT_EXEC)
    sp,reset=struct.unpack('<II',data[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    state={'done':False,'entered':False,'read':0,'written':0,'violation':None};read_widths=set();write_widths=set()
    def enter(uc,pc,length_bytes,user):
        assert not state['entered'];state['entered']=True
        active_sp=uc.reg_read(UC_ARM_REG_SP)
        if base<=active_sp<=base+size:assert dest_base+capacity+32<active_sp-1024
        uc.mem_write(source_base,DATA[:capacity])
        uc.mem_write(src,struct.pack('<I',source_base if effective else 0))
        uc.mem_write(dst,struct.pack('<I',dest_base if effective else 0))
        uc.mem_write(length,struct.pack('<I',count))
    def memory(uc,access,address,length_bytes,value,user):
        if access!=UC_MEM_READ and address==results+4 and value==0x600D004D:
            state['done']=True;uc.emu_stop()
        if not state['entered']:return
        bad=False
        if effective==0 and address==0:bad=True
        if source_base-16<=address<source_base+capacity+32:
            bad=access!=UC_MEM_READ or address!=source_base+state['read'] or state['read']+length_bytes>effective
            if not bad:state['read']+=length_bytes;read_widths.add(length_bytes)
        if dest_base-16<=address<dest_base+capacity+32:
            bad=access==UC_MEM_READ or address!=dest_base+state['written'] or state['written']+length_bytes>effective
            if not bad:state['written']+=length_bytes;write_widths.add(length_bytes)
        if bad:
            state['violation']={'address':address,'bytes':length_bytes,'read':access==UC_MEM_READ};uc.emu_stop()
    cpu.hook_add(UC_HOOK_CODE,enter,begin=entry,end=entry)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(reset,0,count=3000000)
    assert state['done'] and state['read']==state['written']==effective,(target.name,count,state)
    assert read_widths==write_widths==({1} if effective else set()),(read_widths,write_widths)
    assert bytes(cpu.mem_read(source_base,capacity))==DATA[:capacity]
    assert bytes(cpu.mem_read(dest_base,effective))==DATA[:effective]
    assert bytes(cpu.mem_read(dest_base-16,16))==bytes([165])*16
    assert bytes(cpu.mem_read(dest_base+effective,capacity-effective+32))==bytes([165])*(capacity-effective+32)
    return {'count':count,'effectiveCount':effective,'status':'passed','inputBytesRead':state['read'],
            'outputBytesWritten':state['written'],'readWidths':sorted(read_widths),'writeWidths':sorted(write_widths),
            'zeroCountUsesNullPointers':effective==0,'sourceUnchanged':True,'destinationGuardsUnchanged':True}


def main():
    source=ROOT/'tests/fixtures/MemoryCountProbe.mpas'
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'runtimeSha256':native.sizes.sha(ROOT/'compat/runtime/MikroCompat.pas'),
            'targets':{},'scope':'Dynamic DWord counts are narrowed to Word. Zero-effective copies use null pointers. Exact sequential one-byte reads/writes; unchanged source and full destination guards. Large cases skipped when two buffers do not fit reserved actual target RAM.'}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            rows={};report['targets'][target.name]=rows
            compiler=native.prepare_native(target)
            for profile in ['native','debug','release']:
                if profile=='native':
                    out,built=native.build_native(compiler,target,source,[],libraries=['__Lib_String.emcl'])
                    native_compiler=compiler
                else:
                    out=WORK/target.name/profile;built=apc.build(source,[],out,profile,target=target.name);native_compiler=None
                cases=[observe(out,target,n,native_compiler) for n in COUNTS]
                rows[profile]={'binSha256':built['sha256'],'cases':cases,
                               'nativeInputs':built['inputHashes'] if profile=='native' else {}}
                print(target.name,profile,sum(c['status']=='passed' for c in cases),'exact byte-copy cases passed',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/memory-count-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
