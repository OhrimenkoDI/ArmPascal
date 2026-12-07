"""Observe the signed loop counter in the unchanged Aero15t Word-length CRC16."""
import json
import re
import shutil
import struct
import compare_targets as native
from run_crc16 import crc16,SOURCES
from emulator_version import engine_info
from compat.targets import TARGETS
import apc
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_CODE,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR

ROOT=native.ROOT
WORK=ROOT/'build/crc16-boundaries'
MARKER=0x600D0049
COUNTS=[0,1,100,255,256,1024,32766,32767,32768,32769,65534,65535]
DATA=bytes((i*37+11)&255 for i in range(65535))
EXPECTED={n:crc16(DATA[:n]) for n in COUNTS}


def observe(out,target,count,compiler=None):
    name='Crc16BoundaryProbe'
    if compiler:
        listing=(out/(name+'.lst')).read_text(encoding='cp1251')
        symbols={s:int(a,16) for a,n,s in re.findall(r'^(0x[\dA-Fa-f]+)\s+\[(\d+)\]\s+(\S+)',listing,re.M)}
    else:
        symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
    def find(name):
        addresses=[v for k,v in symbols.items() if k.lower()=='_'+name.lower() or k.lower().endswith('_$$_'+name.lower())]
        assert len(addresses)==1,(name,addresses)
        return addresses[0]
    entry=find('BenchCRC');results=find('Results');pointer=find('ProbePointer');length=find('ProbeCount')
    config=native.machine(target,compiler)
    input_base,input_size=config['ramRegions'][0]
    input_base+=4096;capacity=min(65535,input_size-6144)
    if count>capacity:return {'count':count,'status':'skipped: insufficient target RAM for separate input and stack','capacity':capacity}
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS);cpu.ctl_set_cpu_model(config['cpuModel'])
    for base,size in config['regions']:cpu.mem_map(base,size)
    for base,size in config['ramRegions']:cpu.mem_write(base,b'\xa5'*size)
    data=(out/(name+'.bin')).read_bytes();cpu.mem_write(config['flashBase'],data)
    cpu.mem_protect(config['flashBase'],config['regions'][0][1],UC_PROT_READ|UC_PROT_EXEC)
    sp,reset=struct.unpack('<II',data[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    state={'done':False,'entered':False,'inputBytesRead':0,'violation':None}
    def enter(uc,pc,size,user):
        assert not state['entered'];state['entered']=True
        assert input_base+max(count,1)<uc.reg_read(UC_ARM_REG_SP)-1024,'Input overlaps active stack'
        uc.mem_write(input_base,DATA[:max(count,1)])
        uc.mem_write(pointer,struct.pack('<I',input_base));uc.mem_write(length,struct.pack('<H',count))
    def memory(uc,access,addr,size,value,user):
        if access!=UC_MEM_READ and addr==results+4 and value==MARKER:
            state['done']=True;uc.emu_stop()
        # Include guard bytes past the largest input. The first out-of-bounds
        # read must still be caught when count equals the allocated capacity.
        if state['entered'] and input_base-16<=addr<input_base+capacity+1024:
            if access!=UC_MEM_READ or addr!=input_base+state['inputBytesRead'] or addr+size>input_base+count:
                state['violation']={'address':addr,'size':size,'write':access!=UC_MEM_READ};uc.emu_stop()
            else:state['inputBytesRead']+=size
    cpu.hook_add(UC_HOOK_CODE,enter,begin=entry,end=entry)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(reset,0,count=5000000)
    assert state['entered'],'Probe not entered'
    value=struct.unpack('<I',cpu.mem_read(results,4))[0] if state['done'] else None
    status='returned' if state['done'] else ('input violation' if state['violation'] else 'instruction limit')
    return {'count':count,'status':status,'value':value,'reference':EXPECTED[count],
            'inputBytesRead':state['inputBytesRead'],'correct':state['done'] and value==EXPECTED[count] and state['inputBytesRead']==count,
            'violation':state['violation']}


def main():
    source=ROOT/'tests/fixtures/Crc16BoundaryProbe.mpas'
    snapshot=ROOT/'legacy-snapshots/autonomy-20261206/Aero15t/Libs/uCRC16.mpas'
    assert native.sizes.sha(snapshot)==SOURCES['Aero15t']
    unit=WORK/'inputs/uCRC16.mpas';unit.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(snapshot,unit)
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'sourceSha256':native.sizes.sha(source),'unitSha256':native.sizes.sha(unit),'targets':{},
            'scope':'Word-length crc161 from unchanged Aero15t source. Inputs injected at caller entry into actual target RAM; sequential reads bounded by requested count. Instruction limit is a guard, not a speed result.'}
    try:
        for target in TARGETS.values():
            row={};report['targets'][target.name]=row
            for profile in ['native','native-o5-ssa','debug','release']:
                compiler=None
                if profile.startswith('native'):
                    native.WORK=WORK/profile;compiler=native.prepare_native(target)
                    out,built=native.build_native(compiler,target,source,[unit],options=['-O11111115','-SSA'] if profile.endswith('ssa') else [])
                    inputs=built['inputHashes']
                else:
                    out=WORK/target.name/profile;built=apc.build(source,[unit],out,profile,target=target.name);inputs={}
                cases=[observe(out,target,n,compiler) for n in COUNTS]
                for case in cases:
                    if case['status'].startswith('skipped:'):continue
                    expected=(EXPECTED[case['count']],case['count']) if case['count']<=32768 else (65535,0)
                    assert case['status']=='returned' and (case['value'],case['inputBytesRead'])==expected,case
                row[profile]={'binSha256':built['sha256'],'inputs':inputs,'cases':cases}
                print(target.name,profile,[(r['count'],r['status'],r.get('value'),r.get('inputBytesRead'),r.get('correct')) for r in cases],flush=True)
        report['status']='passed investigation'
        report['finding']='Native baseline, native O5+SSA, FPC Debug and Release agree: tested counts above 32768 return FFFF with zero input reads. The signed 16-bit loop counter truncates the upper bound.'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/crc16-boundary-investigation.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
