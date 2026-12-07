"""Dynamic memcpy sizes/alignment: executed instructions, not hardware timing."""
import json
import re
import struct
from pathlib import Path
import compare_targets as native
from emulator_version import engine_info
from compat.targets import TARGETS
import apc
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_CODE,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR,UC_ARM_REG_LR

ROOT=native.ROOT
WORK=ROOT/'build/memory-speed'
SIZES=[0,1,7,16,64,256,1024]
CAPACITY=1056
DATA=bytes((i*37+11)&255 for i in range(CAPACITY))


def measure(out,target,count,source_offset,dest_offset,compiler=None):
    name='MemoryCountProbe'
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
    source_base=base+2048;dest_base=base+4096
    source=source_base+source_offset;dest=dest_base+dest_offset
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS);cpu.ctl_set_cpu_model(config['cpuModel'])
    for address,length_bytes in config['regions']:cpu.mem_map(address,length_bytes)
    for address,length_bytes in config['ramRegions']:cpu.mem_write(address,b'\xa5'*length_bytes)
    data=(out/(name+'.bin')).read_bytes();cpu.mem_write(config['flashBase'],data)
    cpu.mem_protect(config['flashBase'],config['regions'][0][1],UC_PROT_READ|UC_PROT_EXEC)
    sp,reset=struct.unpack('<II',data[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    state={'done':False,'entered':False,'returned':False,'return':None,'sp':None,'read':0,'written':0}
    metrics={key:0 for key in ['instructions','dataReads','dataWrites','readBytes','writeBytes','observedStackBytes']}
    def code(uc,pc,length_bytes,user):
        if pc==entry:
            assert not state['entered'];state['entered']=True
            active_sp=uc.reg_read(UC_ARM_REG_SP)
            if base<=active_sp<=base+size:assert dest_base+CAPACITY+32<active_sp-1024
            assert max(src,dst,length,results+8)<source_base-16
            uc.mem_write(source_base,DATA)
            uc.mem_write(src,struct.pack('<I',source if count else 0))
            uc.mem_write(dst,struct.pack('<I',dest if count else 0))
            uc.mem_write(length,struct.pack('<I',count))
            state['sp']=active_sp;state['return']=uc.reg_read(UC_ARM_REG_LR)&~1
        if pc==state['return']:
            state['return']=None;state['returned']=True
        if state['return'] is not None:
            metrics['instructions']+=1
            metrics['observedStackBytes']=max(metrics['observedStackBytes'],state['sp']-uc.reg_read(UC_ARM_REG_SP))
    def memory(uc,access,address,length_bytes,value,user):
        if access!=UC_MEM_READ and address==results+4 and value==0x600D004D:
            assert state['returned'] and state['return'] is None
            state['done']=True;uc.emu_stop()
        if not state['entered']:return
        if count==0:assert address!=0,'Zero count dereferenced null'
        if source_base-16<=address<source_base+CAPACITY+32:
            assert access==UC_MEM_READ and length_bytes==1
            assert address==source+state['read'] and state['read']<count
            state['read']+=1
        if dest_base-16<=address<dest_base+CAPACITY+32:
            assert access!=UC_MEM_READ and length_bytes==1
            assert address==dest+state['written'] and state['written']<count
            state['written']+=1
        if state['return'] is not None:
            read=access==UC_MEM_READ
            metrics['dataReads' if read else 'dataWrites']+=1
            metrics['readBytes' if read else 'writeBytes']+=length_bytes
    cpu.hook_add(UC_HOOK_CODE,code);cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(reset,0,count=200000)
    assert state['done'] and state['read']==state['written']==count,(target.name,count,state)
    assert bytes(cpu.mem_read(results,8))==struct.pack('<II',1,0x600D004D)
    assert bytes(cpu.mem_read(source_base,CAPACITY))==DATA
    expected=bytearray([165])*(CAPACITY+48)
    expected[16+dest_offset:16+dest_offset+count]=DATA[source_offset:source_offset+count]
    assert bytes(cpu.mem_read(dest_base-16,CAPACITY+48))==expected
    return {'count':count,'sourceOffset':source_offset,'destinationOffset':dest_offset,**metrics}


def main():
    source=ROOT/'tests/fixtures/MemoryCountProbe.mpas'
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'runtimeSha256':native.sizes.sha(ROOT/'compat/runtime/MikroCompat.pas'),
            'scriptSha256':native.sizes.sha(Path(__file__)),
            'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
            'sizes':SIZES,'targets':{},
            'metric':'BenchCopy entry through return, nested memcpy included, caller BL/startup/result stores excluded. Global pointer/count loads and count narrowing included. Instructions and data accesses, NOT cycles or hardware time.',
            'scope':'4 source x4 destination byte offsets x7 dynamic sizes; whole destination and guards checked, source unchanged, exact sequential byte reads/writes. Zero count uses null pointers. RAM buffers are injected and excluded from static RAM build figures.',
            'profiles':{'native':'baseline','native-o5-ssa':'-O11111115 -SSA; not an exhaustive option search','debug':'FPC -O-','release':'FPC -O2'}}
    try:
        for target in TARGETS.values():
            rows={};report['targets'][target.name]=rows
            for profile in report['profiles']:
                is_native=profile.startswith('native')
                if is_native:
                    native.WORK=WORK/profile;compiler=native.prepare_native(target)
                    out,built=native.build_native(compiler,target,source,[],libraries=['__Lib_String.emcl'],
                                                 options=['-O11111115','-SSA'] if profile=='native-o5-ssa' else [])
                else:
                    out=WORK/target.name/profile;built=apc.build(source,[],out,profile,target=target.name);compiler=None
                cases=[measure(out,target,count,so,do,compiler) for count in SIZES for so in range(4) for do in range(4)]
                metrics=['instructions','dataReads','dataWrites','readBytes','writeBytes']
                totals={key:sum(c[key] for c in cases) for key in metrics}
                totals.update(calls=len(cases),copiedBytes=sum(c['count'] for c in cases),
                              observedStackBytes=max(c['observedStackBytes'] for c in cases))
                by_size={str(count):{key:[min(c[key] for c in cases if c['count']==count),
                                        max(c[key] for c in cases if c['count']==count)]
                                    for key in [*metrics,'observedStackBytes']} for count in SIZES}
                rows[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBinBytes' if is_native else 'flashBytes'],
                               'staticRamBytes':built['staticRamBytes'],'nativeInputs':built.get('inputHashes',{}),
                               'cases':cases,'totals':totals,'bySizeMinMax':by_size}
                print(target.name,profile,totals,flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/memory-speed.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
