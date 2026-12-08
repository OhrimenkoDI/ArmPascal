"""Measure CLI6Process boundaries in already verified CLI+PWM images."""
import json
import re
import struct
import compare_targets as native
from emulator_version import engine_info
from compat.targets import TARGETS
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_CODE,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE,UC_MEM_READ,UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR,UC_ARM_REG_LR

ROOT=native.ROOT
WORK=ROOT/'build/cli-pwm-tests'


def measure(out,target,expected,compiler=None):
    name='CliPWMProbe';is_native=compiler is not None
    if is_native:
        listing=(out/(name+'.lst')).read_text(encoding='cp1251')
        symbols={s:int(a,16) for a,n,s in re.findall(r'^(0x[\dA-Fa-f]+)\s+\[(\d+)\]\s+(\S+)',listing,re.M)}
    else:
        symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
    def find(predicate):
        addresses=[v for k,v in symbols.items() if predicate(k)]
        assert len(addresses)==1,addresses
        return addresses[0]
    entry=find(lambda k:k=='_CLI6Process' or k=='UCLI6_$$_CLI6PROCESS')
    results=find(lambda k:k=='_Results' or k.endswith('_$$_RESULTS'))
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
        if pc==entry:
            assert state['return'] is None,'Recursive scope not supported'
            state['return']=uc.reg_read(UC_ARM_REG_LR)&~1;state['sp']=uc.reg_read(UC_ARM_REG_SP)
            calls.append({'instructions':0,'dataReads':0,'dataWrites':0,'readBytes':0,'writeBytes':0,'observedStackBytes':0})
        if state['return'] is not None:
            row=calls[-1];row['instructions']+=1
            row['observedStackBytes']=max(row['observedStackBytes'],state['sp']-uc.reg_read(UC_ARM_REG_SP))
    def memory(uc,access,addr,size,value,user):
        if access!=UC_MEM_READ and addr==results+80*4 and value==0x600D0042:
            assert state['return'] is None
            state['done']=True;uc.emu_stop()
        if state['return'] is not None:
            row=calls[-1];read=access==UC_MEM_READ
            row['dataReads' if read else 'dataWrites']+=1
            row['readBytes' if read else 'writeBytes']+=size
    cpu.hook_add(UC_HOOK_CODE,code);cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(reset,0,count=2000000)
    assert state['done'] and len(calls)==20
    actual=list(struct.unpack('<80I',cpu.mem_read(results,320)))
    assert actual==expected,(target.name,'measurement changed results')
    totals={k:sum(c[k] for c in calls) for k in calls[0] if k!='observedStackBytes'}
    totals['observedStackBytes']=max(c['observedStackBytes'] for c in calls)
    return {'calls':calls,'totals':totals}


def main():
    baseline_path=ROOT/'reports/cli-pwm-tests.json';baseline=json.loads(baseline_path.read_text())
    assert baseline['status']=='passed'
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'baselineSha256':native.sizes.sha(baseline_path),'cases':[c['name'] for c in baseline['cases']],
            'metric':'Instructions/data accesses inside 20 CLI6Process calls, nested calls including USB/Timer/Flash test models included. Startup, input preparation, result hashing and caller BL excluded. Not cycles or hardware time.',
            'nativeOptions':'Baseline and -O11111115 -SSA. Not an exhaustive flag search for this probe.','targets':{}}
    try:
        for name in baseline['targets']:
            target = TARGETS[name]
            previous=baseline['targets'][target.name];expected=previous['nativeValues']
            row={};report['targets'][target.name]=row
            for profile in ['native','debug','release']:
                is_native=profile=='native'
                out=WORK/'native'/target.name/'mikroPascal' if is_native else WORK/target.name/profile
                image=out/'CliPWMProbe.bin'
                recorded=previous['nativeBinSha256'] if is_native else previous['profiles'][profile]['binSha256']
                assert native.sizes.sha(image)==recorded,(target.name,profile,'image changed')
                row[profile]={'binSha256':recorded,**measure(out,target,expected,WORK/'native/compiler' if is_native else None)}
                print(target.name,profile,row[profile]['totals'],flush=True)
            native.WORK=WORK/'native-o5-ssa'
            compiler=native.prepare_native(target)
            source=WORK/'inputs/CliPWMProbe.mpas'
            units=[WORK/'inputs/uCLI6.mpas',WORK/'inputs/uPWM.mpas',ROOT/'tests/fixtures/uUSBOTGCDC401.mpas',
                   ROOT/'tests/fixtures/pwm-model/uFlash.mpas',ROOT/'tests/fixtures/pwm-model/uTim3DMA401.mpas']
            assert all(native.sizes.sha(p)==baseline['inputSha256'][p.name] for p in [source,*units]),'Inputs changed'
            out,built=native.build_native(compiler,target,source,units,options=['-O11111115','-SSA'],libraries=['__Lib_String.emcl'])
            row['native-o5-ssa']={'binSha256':built['sha256'],'flashBytes':built['flashBinBytes'],
                'staticRamBytes':built['staticRamBytes'],'inputs':built['inputHashes'],
                **measure(out,target,expected,compiler)}
            print(target.name,'native-o5-ssa',row['native-o5-ssa']['totals'],flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/cli-pwm-speed.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
