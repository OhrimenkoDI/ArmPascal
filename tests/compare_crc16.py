"""Boundary-specific CRC16 measurements; includes native O5+SSA, not cycles."""
import json
import re
import struct
import compare_targets as native
from run_crc16 import WORK,MARKER,expected_values
from emulator_version import engine_info
from compat.targets import TARGETS
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_CODE,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR,UC_ARM_REG_LR

ROOT=native.ROOT


def measure(out,target,expected,compiler=None):
    name='Crc16Probe'
    if compiler:
        listing=(out/(name+'.lst')).read_text(encoding='cp1251')
        symbols={s:int(a,16) for a,n,s in re.findall(r'^(0x[\dA-Fa-f]+)\s+\[(\d+)\]\s+(\S+)',listing,re.M)}
    else:
        symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
    def find(predicate):
        addresses=[v for k,v in symbols.items() if predicate(k.lower())]
        assert len(addresses)==1,addresses
        return addresses[0]
    entries={find(lambda k:k=='_'+n or k.startswith('ucrc16_$$_'+n+'$')):n for n in ('crc16','crc161')}
    results=find(lambda k:k=='_results' or k.endswith('_$$_results'))
    config=native.machine(target,compiler)
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS);cpu.ctl_set_cpu_model(config['cpuModel'])
    for base,size in config['regions']:cpu.mem_map(base,size)
    for base,size in config['ramRegions']:cpu.mem_write(base,b'\xa5'*size)
    data=(out/(name+'.bin')).read_bytes();cpu.mem_write(config['flashBase'],data)
    cpu.mem_protect(config['flashBase'],config['regions'][0][1],UC_PROT_READ|UC_PROT_EXEC)
    sp,reset=struct.unpack('<II',data[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    calls=[];state={'return':None,'sp':sp,'done':False}
    def code(uc,pc,length,user):
        if pc==state['return']:state['return']=None
        if pc in entries:
            assert state['return'] is None,'Recursive scope not supported'
            state['return']=uc.reg_read(UC_ARM_REG_LR)&~1;state['sp']=uc.reg_read(UC_ARM_REG_SP)
            calls.append({'routine':entries[pc],'instructions':0,'dataReads':0,'dataWrites':0,'readBytes':0,'writeBytes':0,'observedStackBytes':0})
        if state['return'] is not None:
            row=calls[-1];row['instructions']+=1
            row['observedStackBytes']=max(row['observedStackBytes'],state['sp']-uc.reg_read(UC_ARM_REG_SP))
    def memory(uc,access,addr,size,value,user):
        if access!=UC_MEM_READ and addr==results+len(expected)*4 and value==MARKER:
            assert state['return'] is None
            state['done']=True;uc.emu_stop()
        if state['return'] is not None:
            row=calls[-1];read=access==UC_MEM_READ
            row['dataReads' if read else 'dataWrites']+=1
            row['readBytes' if read else 'writeBytes']+=size
    cpu.hook_add(UC_HOOK_CODE,code);cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(reset,0,count=2000000)
    assert state['done'] and len(calls)==55
    actual=list(struct.unpack('<'+str(len(expected))+'I',cpu.mem_read(results,len(expected)*4)))
    assert actual==expected,(target.name,'measurement changed results')
    totals={}
    for routine,count in [('crc16',28),('crc161',27)]:
        selected=[c for c in calls if c['routine']==routine]
        assert len(selected)==count
        totals[routine]={k:sum(c[k] for c in selected) for k in calls[0] if k not in ('routine','observedStackBytes')}
        totals[routine]['observedStackBytes']=max(c['observedStackBytes'] for c in selected)
        totals[routine]['calls']=count
    return {'calls':calls,'totals':totals}


def main():
    baseline_path=ROOT/'reports/crc16-tests.json';baseline=json.loads(baseline_path.read_text())
    assert baseline['status']=='passed'
    expected=expected_values();assert expected==baseline['expected']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'baselineSha256':native.sizes.sha(baseline_path),'projects':{},
            'metric':'Instructions/data accesses inside 28 crc16 and 27 crc161 calls. Startup, input preparation, result stores and caller BL excluded. Not cycles or hardware time.',
            'nativeOptions':'Baseline and -O11111115 -SSA. Not an exhaustive flag search for this probe.'}
    try:
        for project,project_row in baseline['projects'].items():
            rows={};report['projects'][project]=rows
            for target in TARGETS.values():
                previous=project_row['targets'][target.name]
                row={};rows[target.name]=row
                for profile in ['native','debug','release']:
                    is_native=profile=='native'
                    out=WORK/project/'native'/target.name/'mikroPascal' if is_native else WORK/project/target.name/profile
                    recorded=previous['nativeBinSha256'] if is_native else previous['profiles'][profile]['binSha256']
                    assert native.sizes.sha(out/'Crc16Probe.bin')==recorded,'Image changed'
                    row[profile]={'binSha256':recorded,**measure(out,target,expected,WORK/project/'native/compiler' if is_native else None)}
                native.WORK=WORK/project/'native-o5-ssa'
                compiler=native.prepare_native(target)
                source=ROOT/'tests/fixtures/Crc16Probe.mpas';unit=WORK/project/'inputs/uCRC16.mpas'
                assert native.sizes.sha(source)==baseline['probeSha256'] and native.sizes.sha(unit)==project_row['unitSha256']
                out,built=native.build_native(compiler,target,source,[unit],options=['-O11111115','-SSA'])
                row['native-o5-ssa']={'binSha256':built['sha256'],'flashBytes':built['flashBinBytes'],
                    'staticRamBytes':built['staticRamBytes'],'inputs':built['inputHashes'],**measure(out,target,expected,compiler)}
                print(project,target.name,'O5+SSA',row['native-o5-ssa']['totals'],'FPC Release',row['release']['totals'],flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/crc16-speed.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
